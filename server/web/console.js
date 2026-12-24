'use strict';
const el = id => document.getElementById(id);
const show = (id, value) => el(id).textContent = value;
const color = name => getComputedStyle(document.documentElement).getPropertyValue('--'+name).trim();
let range = 5, data;
const date = (t, seconds = false) => new Date(t * 1000).toTimeString().slice(0, seconds ? 8 : 5);
const minutes = n => n == null ? '—' : Math.floor(n / 60) + 'h ' + String(n % 60).padStart(2, '0') + 'm';
const percent = v => v == null ? '—' : v.toFixed(1) + '%';
function bytes(v) {
  const scale = Math.min(4, Math.floor(Math.log2(Math.max(1, v)) / 10));
  return (v / 1024 ** scale).toFixed(scale ? 1 : 0) + ' ' + ['B','KiB','MiB','GiB','TiB'][scale];
}
function canvas(id) {
  const c = el(id), w = c.clientWidth, h = c.clientHeight, dpr = devicePixelRatio || 1;
  c.width = w * dpr;
  c.height = h * dpr;
  const ctx = c.getContext('2d');
  ctx.scale(dpr, dpr);
  return {ctx, w, h};
}
function setTheme(light) {
  document.documentElement.classList.toggle('light', light);
  document.querySelector('meta[name="theme-color"]').content = color('bg');
  for (const button of document.querySelectorAll('.mode')) {
    button.textContent = light ? 'Dark' : 'Light';
    button.setAttribute('aria-label', 'Switch to ' + (light ? 'dark' : 'light') + ' theme');
  }
  graphs();
}
function plot(id, points, series, low, high, wait) {
  const {ctx,w,h} = canvas(id);
  const mini = id === 'spark';
  const left = mini ? 0 : id === 'drain' ? 60 : 40;
  const bottom = mini ? h : h - 24, top = mini ? 2 : 10, right = mini ? w : w - 2;
  const start = points[0].Time, end = points.at(-1).Time;
  const x = p => end === start ? right : left + (right-left)*(p.Time-start)/(end-start);
  const y = v => bottom - (bottom-top)*(v-low)/(high-low);
  ctx.font = 'bold 11px Zen, sans-serif';
  ctx.fillStyle = color('muted');
  if (!mini) {
    const ticks = id === 'drain' ? 2 : 4;
    for (let j=0; j<=ticks; j++) {
      const v = low+(high-low)*j/ticks;
      ctx.textAlign = 'left';
      ctx.fillText(v.toFixed(ticks === 2 ? 2 : 0)+'%',0,y(v)+4);
      ctx.fillStyle = color('line');
      ctx.fillRect(left, Math.round(y(v)), right-left, 1);
      ctx.fillStyle = color('muted');
    }
    if (points.length > 1) {
      const step = w < 440 ? 2 : 4;
      for(let i=0; i<=step; i++) {
        ctx.textAlign = i === 0 ? 'left' : i === step ? 'right' : 'center';
        ctx.fillText(date(start+(end-start)*i/step,end-start<300),left+(right-left)*i/step,h-2);
      }
    }
  }
  let drew = false;
  for (const [field,color] of series) {
    const fill = ctx.createLinearGradient(0,top,0,bottom);
    fill.addColorStop(0,color);
    fill.addColorStop(1,'transparent');
    let run = [];
    function finish() {
      if (run.length > 1) {
        drew = true;
        ctx.beginPath();
        run.forEach(p => ctx.lineTo(x(p), y(field(p))));
        ctx.lineJoin = 'round';
        ctx.lineWidth = 2;
        ctx.strokeStyle = color;
        ctx.stroke();
        ctx.lineTo(x(run.at(-1)), bottom);
        ctx.lineTo(x(run[0]), bottom);
        ctx.closePath();
        ctx.save();
        ctx.globalAlpha = 0.28;
        ctx.fillStyle = fill;
        ctx.fill();
        ctx.restore();
      }
      run = [];
    }
    for (const p of points) {
      if (field(p) == null || (run.length && p.Time-run.at(-1).Time > 15)) finish();
      if (field(p) != null) run.push(p);
    }
    finish();
  }
  if (!mini && !drew) {
    ctx.fillStyle = color('muted');
    ctx.textAlign = 'center';
    ctx.fillText(wait || 'Collecting samples…',(left+right)/2,(top+bottom)/2-8);
  }
}
function graphs() {
  if (!data) return;
  const h = data.History, points = h.filter(p => p.Time >= h.at(-1).Time - range*60);
  const cpu = [p=>p.CPU,color('accent')];
  plot('spark', points, [cpu], 0, Math.max(5,...points.map(cpu[0]))*1.1);
  plot('usage', points, [cpu,[p=>p.Memory,color('ink')]], 0, 100);
  const levels = points.map(p=>p.Power.Charge).filter(x=>x!=null);
  const min = Math.min(...levels), max = Math.max(...levels);
  const delta = levels.length ? Math.min(100,Math.max(.1,max-min+.04)) : 100;
  const low = levels.length ? Math.max(0,Math.min(100-delta,(max+min-delta)/2)) : 0;
  plot('drain', points, [[p=>p.Power.Charge,color('accent')]], low, low+delta, levels.length ? '' : 'Waiting for battery readings');
}
const powerStatus = el('powerStatus'), details = el('powerDetails'), note = el('powerNote');
powerStatus.onpointerenter = e => { if (e.pointerType === 'mouse') note.hidden = false; };
powerStatus.onpointerleave = e => { if (e.pointerType === 'mouse') note.hidden = true; };
details.onfocus = () => { if (details.matches(':focus-visible')) note.hidden = false; };
details.onblur = () => { note.hidden = true; };
details.onclick = e => { note.hidden = e.pointerType === 'touch' && !note.hidden; };
document.addEventListener('pointerdown', e => {
  if (!powerStatus.contains(e.target)) note.hidden = true;
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') note.hidden = true; });
function renderPower(b) {
  const battery = b.Source === 'On battery';
  const usb = ['USB connected', 'Charging paused', 'Charging enabled'].includes(b.Source);
  const icon = el('supplyIcon');
  icon.parentElement.toggleAttribute('hidden', !(usb || battery));
  icon.setAttribute('href', usb ? '#plug' : '#cell');
  show('source', usb ? 'USB connected' : battery ? 'On battery' : 'Power unknown');
  show('level', b.Charge == null ? '—' : b.Charge.toFixed(2)+'%');
  show('temperature', b.Temperature == null ? '—' : b.Temperature.toFixed(1)+' °C');
  show('powerLabel', battery ? 'Draining' : usb ? 'Charging' : 'Power status');
  if (usb) {
    // The controller reports permission to charge, not measured current.
    show('runtime', b.Source === 'Charging paused' ? 'Paused' :
      b.Source === 'Charging enabled' ? 'Enabled' : 'Unknown');
    if (b.Source === 'Charging paused') {
      const smart = b.Charge != null && b.Charge >= 50;
      if (smart) show('powerLabel', 'Smart charge');
      show('powerNote', smart
        ? 'Charging normally pauses above 70% and may resume below 50% after safety checks.'
        : 'Charging is paused. The controller may be waiting for readings or safety checks.');
    } else if (b.Source === 'Charging enabled') {
      show('powerNote', 'Charging is allowed. Actual battery current is not measured here.');
    } else {
      show('powerNote', 'USB is connected. Charging status is unavailable.');
    }
  } else if (!battery || b.Charge == null) {
    show('runtime', 'No data');
    show('powerNote', 'Waiting for fresh battery readings.');
  } else if (b.Minutes == null) {
    show('runtime', 'Sampling');
    show('powerNote', 'Estimating battery life requires 5 minutes of steady discharge.');
  } else {
    show('runtime', minutes(b.Minutes));
    show('powerNote', 'Estimated battery life based on the last 5 minutes of discharge.');
  }
}
function render(d) {
  data = d;
  el('readings').hidden = false;
  el('offline').hidden = true;
  const p = d.History.at(-1), b = p.Power;
  show('name',d.Server);
  show('live','Live');
  el('live').className = 'ok';
  show('updated','Updated ' + date(p.Time,true));
  show('metadata','Up ' + minutes(Math.floor(d.Uptime/60)));
  show('cpu',percent(p.CPU));
  for (const [label,id,v,total] of [['memory','ram',p.Memory,d.RAM],['storage','disk',p.Storage,d.Disk]]) {
    show(label,percent(v));
    show(id+'Info',bytes(total*v/100)+' of '+bytes(total));
    el(id+'Bar').value = v;
  }
  show('down',bytes(p.Down)+'/s');
  show('up',bytes(p.Up)+'/s');
  renderPower(b);
  const services = d.Services;
  show('count', services ? services.Running + ' of ' + services.Loaded + ' running' : 'Unavailable');
  graphs();
}
async function refresh() {
  try {
    const res = await fetch('/api/overview', {
      credentials:'omit', redirect:'error', signal:AbortSignal.timeout(15000)
    });
    if (!res.ok) throw Error();
    const d=await res.json();
    render(d);
  } catch {
    el('offline').hidden=false;
    el('readings').hidden=true;
    show('metadata','');
    show('name',data?.Server || 'Server');
    if (!data) show('updated','');
    show('live','Disconnected');
    el('live').className='';
  }
  setTimeout(refresh,5000);
}
el('range').onclick=e=>{
  if (!e.target.dataset.minutes) return;
  range=Number(e.target.dataset.minutes);
  for (const button of el('range').children) button.setAttribute('aria-pressed',String(button===e.target));
  graphs();
};
window.addEventListener('resize',graphs);
for (const button of document.querySelectorAll('.mode')) {
  button.onclick = () => {
    const light = !document.documentElement.classList.contains('light');
    setTheme(light);
    try { localStorage.setItem('theme', light ? 'light' : 'dark'); } catch {}
  };
}
setTheme(document.documentElement.classList.contains('light'));
document.fonts.ready.then(graphs);
refresh();
