"""Sound-only bridge. It never creates, replaces, or overlays the native map."""
import streamlit as st

HTML = """
<div class="sound-box">
 <div class="controls">
  <button type="button" data-test>Test sound</button>
  <button type="button" data-states>Play state counts ↓</button>
  <button type="button" data-ranking>Play bird ranking ↓</button>
  <button type="button" data-stop>Stop</button>
  <label><input type="checkbox" data-enabled checked> Selection sounds</label>
  <label>Volume <input type="range" data-volume min="0" max="0.16" step="0.01" value="0.08"></label>
 </div>
 <p class="status" role="status" aria-live="polite">Click a state or select a park to hear its value. Hover shows chart details.</p>
 <details><summary>Keyboard listening / native audio alternative</summary>
  <label>State count <select data-state-choice></select></label>
  <label>Bird ranking <select data-park-choice></select></label>
  <audio controls data-native aria-label="Native player for the latest selected value"></audio>
  <p>Same sound pattern as Mammal Explorer: 180 + 7 × value Hz; 0.25-second sine tone. Missing counts have no tone.</p>
 </details>
</div>
"""
CSS = """
:host{font:13px/1.55 Arial,sans-serif;color:#20221f}
.sound-box{background:#f0ede5;padding:12px 15px;margin-top:6px}
.controls{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
button,select{font:inherit;background:white;border:1px solid #a6a69e;border-radius:0;padding:7px 10px;color:#222;cursor:pointer}
button:hover{border-color:#98502c}
.controls label{display:flex;align-items:center;gap:5px}
input[type=range]{width:95px;accent-color:#98502c}input[type=checkbox]{accent-color:#98502c}
.status{margin:7px 0 2px;font-size:12px;color:#575951}
details{margin-top:6px;font-size:12px}details label{display:block;margin:6px 0}
select{max-width:100%;margin-left:6px}
audio{display:block;height:32px;width:280px;max-width:100%}
button:focus-visible,input:focus-visible,select:focus-visible,summary:focus-visible{outline:3px solid #98502c;outline-offset:3px}
summary{cursor:pointer}
"""
JS = r"""
function makeWave(value,volume){
 const rate=22050,n=Math.floor(rate*.25),b=new ArrayBuffer(44+n*2),v=new DataView(b);
 const text=(off,s)=>{for(let i=0;i<s.length;i++)v.setUint8(off+i,s.charCodeAt(i));};
 text(0,'RIFF');v.setUint32(4,36+n*2,true);text(8,'WAVEfmt ');v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,1,true);v.setUint32(24,rate,true);v.setUint32(28,rate*2,true);v.setUint16(32,2,true);v.setUint16(34,16,true);text(36,'data');v.setUint32(40,n*2,true);
 const frequency=180+7*value;
 for(let i=0;i<n;i++){const t=i/rate;let gain=t<.025?volume*t/.025:volume*Math.exp(Math.log(.001/Math.max(volume,.001))*(Math.min(t,.24)-.025)/.215);v.setInt16(44+i*2,Math.round(32767*gain*Math.sin(2*Math.PI*frequency*t)),true);}
 return URL.createObjectURL(new Blob([b],{type:'audio/wav'}));
}
function sharedSound(){
 if(!window.__mammalBirdSound)window.__mammalBirdSound={
  audio:null,currentTone:null,enabled:true,volume:.08,timer:null,serial:0,native:null,
  unlock(){
   if(!this.enabled)return Promise.resolve(false);
   try{const Audio=window.AudioContext||window.webkitAudioContext;if(!Audio)return Promise.resolve(false);if(!this.audio||this.audio.state==='closed')this.audio=new Audio();if(this.audio.state==='running')return Promise.resolve(true);
    return Promise.race([this.audio.resume().then(()=>this.audio.state==='running'),new Promise(resolve=>setTimeout(()=>resolve(false),700))]);
   }catch(_){return Promise.resolve(false);}
  },
  stop(){clearTimeout(this.timer);this.timer=null;if(this.currentTone){try{this.currentTone.stop();}catch(_){}this.currentTone=null;}if(this.native)this.native.pause();},
  async playTone(value){
   if(!this.enabled||this.volume<=0||value===null||!Number.isFinite(value)||value<0)return 'silent';
   if(this.native){if(this.nativeURL)URL.revokeObjectURL(this.nativeURL);this.nativeURL=makeWave(value,this.volume);this.native.src=this.nativeURL;}
   const ready=await this.unlock();this.stop();
   if(!ready){if(!this.native)throw new Error('Use Test sound to enable playback.');this.native.volume=1;this.native.muted=false;await this.native.play();return 'native WAV';}
   const o=this.audio.createOscillator(),g=this.audio.createGain(),t=this.audio.currentTime;
   o.type='sine';o.frequency.value=180+7*value;
   g.gain.setValueAtTime(0,t);g.gain.linearRampToValueAtTime(this.volume,t+.025);g.gain.exponentialRampToValueAtTime(.001,t+.24);
   o.connect(g);g.connect(this.audio.destination);this.currentTone=o;o.start(t);o.stop(t+.25);
   o.onended=()=>{o.disconnect();g.disconnect();if(this.currentTone===o)this.currentTone=null;};return 'Mammal sine';
  }
 };
 return window.__mammalBirdSound;
}
export default function(component){
 const {parentElement:root,data,setTriggerValue}=component,bus=sharedSound(),status=root.querySelector('.status');
 const native=root.querySelector('[data-native]');bus.native=native;native.src=makeWave(50,bus.volume);
 const show=s=>status.textContent=s;
 const play=async item=>{if(!item||item.value===null){bus.stop();native.removeAttribute('src');native.load();show('Count not recorded — no tone.');return;}try{const engine=await bus.playTone(item.value);show(`${item.label}: ${item.value} · ${180+7*item.value} Hz · ${engine}`);}catch(e){show(`Playback could not start: ${e.message}. Use the native audio Play control below.`);native.src=makeWave(item.value,bus.volume);root.querySelector('details').open=true;}};
 // Unlock inside the original map/chart user gesture. Backend selection then
 // sends only the value; the map's native renderer and tile source stay intact.
 let press=null;
 const unlock=e=>{press=e?{x:e.clientX,y:e.clientY}:null;if(bus.enabled)bus.unlock();};
 let mapReadTimer=null;
 const mapClick=e=>{
  const inside=e.target instanceof Element&&e.target.closest('.st-key-birds_map');
  if(!inside||!press||Math.hypot(e.clientX-press.x,e.clientY-press.y)>6)return;
  clearTimeout(mapReadTimer);
  // Let the existing Deck tooltip finish its GPU pick; do not add a map layer.
  mapReadTimer=setTimeout(()=>{
   const titles=[...document.querySelectorAll('.st-key-birds_map b, .deck-tooltip b, #deckgl-tooltip b')];
   const found=data.states.find(item=>titles.some(title=>title.textContent.trim()===item.name&&title.getBoundingClientRect().width>0));
   if(!found)return;
   bus.lastSelection={key:'state:'+found.code,time:performance.now()};
   play(found);setTriggerValue('map_state',found.code);
  },60);
 };
 const key=e=>{if(e.key==='Enter'||e.key===' ')unlock();if(e.key==='Escape'){bus.stop();show('Sound stopped.');}};
 document.addEventListener('pointerdown',unlock,true);document.addEventListener('keydown',key,true);document.addEventListener('click',mapClick,true);
 root.querySelector('[data-test]').onclick=()=>{bus.enabled=true;root.querySelector('[data-enabled]').checked=true;play({label:'Test value',value:50});};
 root.querySelector('[data-stop]').onclick=()=>{bus.stop();show('Sound stopped.');};
 const check=root.querySelector('[data-enabled]');check.checked=bus.enabled;check.onchange=()=>{bus.enabled=check.checked;if(!bus.enabled)bus.stop();};
 const volume=root.querySelector('[data-volume]');volume.value=bus.volume;volume.oninput=()=>{bus.volume=Number(volume.value);};
 function populate(selector,items){const el=root.querySelector(selector);el.replaceChildren();items.forEach((item,index)=>{const opt=document.createElement('option');opt.value=index;opt.textContent=`${item.label}: ${item.value}`;el.append(opt);});el.onchange=()=>play(items[Number(el.value)]);}
 populate('[data-state-choice]',data.states);populate('[data-park-choice]',data.ranking);
 let token=0;
 async function sequence(items){bus.stop();bus.enabled=true;check.checked=true;const mine=++token;let i=0;
  const next=async()=>{if(mine!==token)return;if(i>=items.length){show('Sequence finished.');return;}await play(items[i++]);if(mine===token)bus.timer=setTimeout(next,370);};await next();}
 root.querySelector('[data-states]').onclick=()=>sequence(data.states);
 root.querySelector('[data-ranking]').onclick=()=>sequence(data.ranking);
 root.querySelector('[data-stop]').onclick=()=>{token++;bus.stop();show('Sound stopped.');};
 native.onplay=()=>{bus.enabled=true;check.checked=true;};
 const event=data.event;
 if(event&&event.serial>bus.serial){bus.serial=event.serial;const recent=bus.lastSelection;const duplicate=recent&&recent.key===event.kind+':'+event.code&&performance.now()-recent.time<1800;if(bus.enabled&&!duplicate)play(event);}
 return ()=>{token++;document.removeEventListener('pointerdown',unlock,true);document.removeEventListener('keydown',key,true);document.removeEventListener('click',mapClick,true);clearTimeout(mapReadTimer);clearTimeout(bus.timer);};
}
"""
SOUND_VIEW = st.components.v2.component('bird_mammal_sound_only',html=HTML,css=CSS.replace("}","}\n"),js=JS)
