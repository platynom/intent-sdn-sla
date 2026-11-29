"""Read-only E17 summaries and a separate, embedded scaling study viewer."""
from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

import networkx as nx
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse

from experiments.e17_scaling import topologies

router = APIRouter()
DATA_DIR = Path(__file__).resolve().parents[2] / "experiments/results/e17_scaling"
CSV_FILES = {
    "phase_a": "summary_phase_a.csv",
    "fault": "summary_phase_a_fault.csv",
    "live": "summary_phase_b.csv",
    "burst": "summary_phase_b_burst.csv",
}


def _number(value: str):
    return None if value.strip().lower() in ("n/a", "") else float(value)


@lru_cache(maxsize=1)
def _load_summaries(sources: tuple) -> dict:
    """Cache by source path and file revision, including changes to missing files."""
    result = {
        "switch_counts": list(topologies.SWITCH_COUNTS),
        "host_counts": list(topologies.HOST_COUNTS),
        "topologies": {},
        "limits": {},
    }
    units = {}
    for phase, filename, _mtime, _size in sources:
        cells = {}
        with Path(filename).open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                metric = row["metric"]
                unit = row.get("unit", units.get(metric))
                units[metric] = unit
                cells.setdefault(row["N"], {}).setdefault(row["H"], {})[metric] = {
                    field: _number(row[field]) for field in ("mean", "ci95_low", "ci95_high")
                }
                cells[row["N"]][row["H"]][metric]["unit"] = unit
        result[phase] = cells

    for n in topologies.SWITCH_COUNTS:
        graph = topologies.build_graph(n)
        cut = nx.minimum_cut_value(graph, "s1", f"s{n}", capacity="bw_mbps") if n > 1 else None
        result["topologies"][str(n)] = {
            "switches": list(topologies.switches(n)),
            "links": [
                {"a": a, "b": b, "bw_mbps": edge["bw_mbps"], "delay_ms": edge["delay_ms"]}
                for a, b, edge in graph.edges(data=True)
            ],
            "paths": nx.edge_connectivity(graph, "s1", f"s{n}") if n > 1 else 0,
            "min_cut_mbps": cut,
        }
        cells = result["phase_a"][str(n)]
        maximum = max(cell["admitted_intents"]["mean"] for cell in cells.values())
        saturation = next((h for h in topologies.HOST_COUNTS
                           if cells[str(h)]["rejection_rate_pct"]["mean"] > 0), None)
        recovery = result["fault"][str(n)]["8"]["fault_recovery_loop_pct"]["mean"]
        result["limits"][str(n)] = {
            "max_admitted": int(maximum),
            "saturation_H": saturation,
            "survives_link_fault": recovery == 100,
            "min_cut_mbps": cut,
        }
    return result


@router.get("/api/scaling")
def scaling_data() -> dict:
    """Return measured summaries and derived limits without accessing operator state."""
    try:
        sources = []
        for phase, name in CSV_FILES.items():
            path = DATA_DIR / name
            info = path.stat()
            sources.append((phase, str(path), info.st_mtime_ns, info.st_size))
        return _load_summaries(tuple(sources))
    except OSError as exc:
        raise HTTPException(503, f"E17 summary CSV unavailable: {exc.filename or exc}") from exc


@router.get("/scaling", response_class=HTMLResponse)
def scaling_page() -> str:
    return SCALING_HTML


SCALING_HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Team 16 | Scaling study (E17)</title>
<style>
:root{color-scheme:dark;--bg:#07111f;--panel:#0e1d2e;--panel2:#0a1726;--line:#20364b;--txt:#edf5ff;--muted:#93a9bf;--teal:#48e0c0;--blue:#82baff;--red:#ff7185;--amber:#ffd166;--green:#61e5a5}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--txt);font:14px/1.5 Inter,system-ui,"Segoe UI",sans-serif}body.embed{background:transparent}body.embed .top{display:none}
.top{padding:14px 24px;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;gap:12px}.top a{color:var(--blue)}.wrap{max-width:1380px;margin:auto;padding:20px 24px 40px;min-width:0}
h1{font-size:18px;margin:0}h2{font-size:17px;margin:0 0 12px}h3{font-size:14px;margin:0}.banner{background:#112c3b;border:1px solid #296375;border-radius:12px;padding:16px;margin-bottom:20px;color:#b3f4e7}
.selectors{display:flex;flex-wrap:wrap;gap:16px 32px;margin-bottom:18px}.selectors fieldset{border:0;padding:0;margin:0;min-width:0}.selectors legend{color:var(--muted);font-size:12px;padding:0 0 7px}.buttons{display:flex;gap:6px;flex-wrap:wrap}
button{font:inherit;color:var(--txt);background:#11263a;border:1px solid var(--line);border-radius:999px;padding:7px 15px;cursor:pointer}button.on{background:var(--teal);color:#04131c;font-weight:700;border-color:var(--teal)}button:focus-visible,a:focus-visible{outline:2px solid var(--amber);outline-offset:3px}
.panel,.card{background:linear-gradient(150deg,var(--panel),var(--panel2));border:1px solid var(--line);border-radius:12px;padding:18px;min-width:0}.panel{margin-bottom:16px}.panel-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}.muted,small{color:var(--muted)}small{display:block;font-size:12px}.topology{display:block;width:100%;height:auto;max-height:320px}.topology text{fill:var(--txt);font:13px system-ui,sans-serif}.topology .edge-label{font-size:12px;fill:var(--muted);paint-order:stroke;stroke:var(--panel2);stroke-width:5px;stroke-linejoin:round}
.cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:16px}.card h3{color:var(--muted);font-weight:500;font-size:12px}.value{font-size:27px;font-weight:750;color:var(--teal);margin:8px 0 2px;overflow-wrap:anywhere}.ci{font-size:11px;color:var(--muted)}.note{color:var(--amber);font-size:11px;margin-top:6px}.secondary{font-size:12px;margin-top:9px;color:var(--txt)}
.limits{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}.limits b{display:block;font-size:18px;margin-bottom:4px}.limits span{font-size:12px;color:var(--muted)}.charts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}.plot{display:block;width:100%;height:auto}.plot text{fill:var(--muted);font:13px system-ui,sans-serif}.legend{display:flex;flex-wrap:wrap;gap:7px 16px;margin:4px 0 0;font-size:12px}.legend span{display:flex;gap:6px;align-items:center}.legend i{display:inline-block;width:16px;height:3px;background:var(--color)}
.table-wrap{max-width:100%;overflow-x:auto}table{width:100%;border-collapse:collapse;min-width:650px;font-size:12px}th{text-align:left;color:var(--muted);font-weight:600}th,td{padding:11px 9px;border-bottom:1px solid var(--line);vertical-align:top}td .ci{display:block}caption{text-align:left;color:var(--muted);padding:0 0 10px}.pass{color:var(--green)}.fail,.error{color:var(--red)}#takeaway{color:var(--teal);font-size:16px}#tooltip{position:fixed;z-index:20;pointer-events:none;background:#081522;border:1px solid var(--blue);border-radius:8px;padding:9px 12px;max-width:calc(100vw - 20px);font-size:12px;box-shadow:0 8px 30px #0008;white-space:pre-line;overflow-wrap:anywhere}
@media(max-width:850px){.cards{grid-template-columns:repeat(2,minmax(0,1fr))}.charts{grid-template-columns:1fr}.limits{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:480px){.wrap{padding:14px 12px 28px}.panel,.card{padding:13px}.value{font-size:22px}.banner{font-size:13px}.top{padding:12px}.topology .edge-label{font-size:13px}.cards{gap:8px}}
</style></head><body>
<header class="top"><h1>Scaling study (E17)</h1><a href="/#scaling">Operator console</a></header>
<main class="wrap">
<div class="banner">Separate study (E17): 1 to 7 switches, 8 to 64 hosts, every link 20 Mbit/s, one Ryu controller. Not the main 7-switch evaluation.</div>
<div id="status" role="status">Loading measured summaries…</div>
<div id="study" hidden>
<div class="selectors"><fieldset><legend>Switches (N)</legend><div class="buttons" id="switches"></div></fieldset><fieldset><legend>Hosts (H)</legend><div class="buttons" id="hosts"></div></fieldset></div>
<section class="panel"><div class="panel-head"><h2 id="topology-title">Study topology</h2><small id="topology-meta"></small></div><div id="topology"></div><small id="host-groups"></small></section>
<section aria-label="Selected cell metrics" class="cards" id="cards"></section>
<section class="panel"><h2 id="limits-title">Limits across tested host counts</h2><div class="limits" id="limits"></div><small>Observed within H = 8, 16, 32, 64. Fault survival refers to the tested single-link fault at H = 8.</small></section>
<div class="charts" id="charts"></div>
<section class="panel"><h2>Live check</h2><div id="live"></div><small>Phase B and burst re-runs are live Mininet / OVS / Ryu measurements. The cards and charts above use Phase A control-plane summaries. Brackets show 95% confidence intervals.</small></section>
<section class="panel"><p id="takeaway"></p></section>
</div></main><div id="tooltip" role="tooltip" hidden></div>
<script>
'use strict';
const $=id=>document.getElementById(id),EMBED=new URLSearchParams(location.search).get('embed')==='1';
if(EMBED)document.body.classList.add('embed');
function postHeight(){if(EMBED&&window.parent!==window)window.parent.postMessage({type:'scaling-height',height:document.documentElement.scrollHeight},location.origin)}
new ResizeObserver(postHeight).observe(document.body);window.addEventListener('resize',()=>{if(data){topology();charts()}postHeight()});
let data,N=4,H=32;
const palette=['#48e0c0','#82baff','#ffd166','#ff91c0','#b69cff','#f69e69'];
const fmt=v=>v==null?'n/a':new Intl.NumberFormat('en',{maximumFractionDigits:3}).format(v);
const metric=(phase,n,h,key)=>data[phase]?.[n]?.[h]?.[key]||{mean:null,ci95_low:null,ci95_high:null,unit:null};
const interval=m=>m.mean==null?'':`95% CI [${fmt(m.ci95_low)}, ${fmt(m.ci95_high)}]`;
const exact=m=>m.mean==null?'n/a':`${m.mean} [95% CI ${m.ci95_low}, ${m.ci95_high}]${m.unit?' '+m.unit:''}`;
function controls(id,values,chosen,label){$(id).innerHTML=values.map(v=>`<button type="button" data-value="${v}" aria-label="${v} ${label}" aria-pressed="${v===chosen}" class="${v===chosen?'on':''}">${v}</button>`).join('');$(id).querySelectorAll('button').forEach(b=>b.onclick=()=>{if(id==='switches')N=Number(b.dataset.value);else H=Number(b.dataset.value);render()})}
function topology(){
 const t=data.topologies[N],narrow=innerWidth<480;let pos={s1:[90,150]};
 if(N===1)pos={s1:[380,150]};
 if(N===2)pos.s2=[670,150];
 if(N===3){pos.s2=[380,150];pos.s3=[670,150]}
 if(N===4){pos.s2=[380,65];pos.s3=[380,235];pos.s4=[670,150]}
 if(N===5){pos.s2=[380,50];pos.s3=[380,150];pos.s4=[380,250];pos.s5=[670,150]}
 if(N===7){pos.s2=[280,50];pos.s3=[480,50];pos.s4=[280,150];pos.s5=[480,150];pos.s6=[380,250];pos.s7=[670,150]}
 if(narrow){for(const s in pos)pos[s]=[45+(pos[s][0]-90)*290/580,60+(pos[s][1]-50)*1.5];if(N===1)pos.s1=[190,210]}
 const edges=t.links.map(l=>{const a=pos[l.a],b=pos[l.b],x=(a[0]+b[0])/2,y=(a[1]+b[1])/2-15;return `<path d="M${a} L${b}" stroke="#40748a" stroke-width="2"/><text text-anchor="middle" class="edge-label" x="${x}" y="${y}"><tspan x="${x}">${l.bw_mbps} Mbit/s</tspan><tspan x="${x}" dy="14">${l.delay_ms} ms</tspan></text>`}).join('');
 const nodes=t.switches.map(s=>`<rect x="${pos[s][0]-27}" y="${pos[s][1]-17}" width="54" height="34" rx="7" fill="#123943" stroke="#48e0c0"/><text x="${pos[s][0]}" y="${pos[s][1]+5}" text-anchor="middle">${s}</text>`).join('');
 const ingress=pos.s1,egress=pos['s'+N],badgeY=narrow?385:207;
 const badges=N===1?`<text x="${ingress[0]}" y="${ingress[1]-50}" text-anchor="middle">${H/2} ingress hosts</text><text x="${ingress[0]}" y="${ingress[1]+50}" text-anchor="middle">${H/2} egress hosts</text>`:`<text x="${ingress[0]}" y="${badgeY-17}" text-anchor="middle">${H/2} hosts</text><text x="${ingress[0]}" y="${badgeY}" text-anchor="middle">ingress</text><text x="${egress[0]}" y="${badgeY-17}" text-anchor="middle">${H/2} hosts</text><text x="${egress[0]}" y="${badgeY}" text-anchor="middle">egress</text>`;
 $('topology-title').textContent=`${N} ${N===1?'switch':'switches'} · ${H} hosts`;
 $('topology-meta').textContent=N===1?'Local switching · one controller':`${t.links.length} links · ${t.paths} link-disjoint paths · one controller`;
 $('topology').innerHTML=`<svg class="topology" viewBox="${narrow?'0 0 380 405':'0 0 760 305'}" role="img" aria-label="${N} switches and ${H} hosts">${edges}${nodes}${badges}</svg>`;
 $('host-groups').textContent=`${H/2} source hosts at s1 → ${H/2} sink hosts at s${N}. Each offered intent requests 2 Mbit/s.`;
}
function cards(){
 const specs=[['Admitted intents','admitted_intents','phase_a'],['Rejection %','rejection_rate_pct','phase_a'],['Utilisation %','utilisation_pct','phase_a'],['Mbit/s per switch','mbps_per_switch','phase_a'],['Fault recovery % (control loop)','fault_recovery_loop_pct','fault'],['Flow rules per switch','flow_rules_per_switch_mean','phase_a'],['Admission time (ms)','mean_admission_ms','phase_a']];
 $('cards').innerHTML=specs.map(([label,key,phase])=>{const m=metric(phase,N,H,key),local=N===1,na=local&&['utilisation_pct','fault_recovery_loop_pct'].includes(key),note=local&&['admitted_intents','mbps_per_switch'].includes(key),extra=key==='admitted_intents'?` <small>of ${H/2} offered</small>`:'';return `<article class="card" data-metric="${key}" title="${exact(m)}"><h3>${label}</h3><div class="value">${na?'n/a':fmt(m.mean)}</div>${extra}<div class="ci">${na?'n/a (no inter-switch links)':interval(m)}</div>${note?'<div class="note">not a capacity result</div>':''}${key==='fault_recovery_loop_pct'?`<div class="secondary">If preemption allowed: ${na?'n/a':fmt(metric('fault',N,H,'fault_recovery_with_preemption_pct').mean)+'%'}</div><div class="ci">${na?'':interval(metric('fault',N,H,'fault_recovery_with_preemption_pct'))}</div>`:''}</article>`}).join('');
}
function limits(){
 const l=data.limits[N],local=N===1;
 $('limits-title').textContent=`Limits · ${N} ${N===1?'switch':'switches'}`;
 const cells=[[`${l.max_admitted}${local?' observed':''}`,local?'admitted at tested loads; not a capacity result':'maximum admitted intents'],[l.saturation_H==null?'None observed':l.saturation_H,'hosts where rejections start'],[local?'n/a':`${fmt(l.min_cut_mbps)} Mbit/s`,'s1 → sN min-cut capacity'],[local?'n/a':l.survives_link_fault?'Yes':'No','survives the tested single-link failure at H = 8']];
 $('limits').innerHTML=cells.map(([v,label])=>`<div><b>${v}</b><span>${label}</span></div>`).join('');
 const capacity=data.phase_a[N][data.host_counts[data.host_counts.length-1]].admitted_mbps.mean;
 $('takeaway').textContent=local?`With one switch, all offered intents are local. ${l.max_admitted} were admitted at the largest tested load; this does not measure inter-switch capacity or link-fault recovery.`:`With ${N} switches the study carries up to ${l.max_admitted} intents (${fmt(capacity)} Mbit/s); ${l.saturation_H==null?'no rejections occurred at tested host counts':'rejections start at '+l.saturation_H+' hosts'}; it ${l.survives_link_fault?'survives':'does not survive'} the tested single-link failure at light load (H = 8).`;
}
function chart({title,key,phase,xHosts,yLabel,excludeLocal=false}){
 const xs=xHosts?data.host_counts:data.switch_counts.filter(n=>!excludeLocal||n!==1),groups=xHosts?data.switch_counts:data.host_counts;
 const series=groups.map((g,i)=>({g,color:palette[i],selected:xHosts?g===N:g===H,points:xs.map(x=>({x,m:metric(phase,xHosts?g:x,xHosts?x:g,key)}))}));
 const valid=series.flatMap(s=>s.points).filter(p=>p.m.mean!=null),max=Math.max(1,...valid.flatMap(p=>[p.m.mean,p.m.ci95_high??p.m.mean]))*1.08;
 const width=innerWidth<480?360:640,left=54,right=width-22,top=25,bottom=236,X=x=>left+(x-xs[0])/(xs[xs.length-1]-xs[0]||1)*(right-left),Y=y=>bottom-y/max*(bottom-top);
 let svg='';
 for(let i=0;i<=4;i++){const v=i*max/4,y=Y(v);svg+=`<path d="M${left} ${y} H${right}" stroke="#20364b"/><text x="${left-9}" y="${y+4}" text-anchor="end">${fmt(v)}</text>`}
 for(const x of xs)svg+=`<text x="${X(x)}" y="${bottom+23}" text-anchor="middle">${x}</text>`;
 svg+=`<path d="M${left} ${top} V${bottom} H${right}" fill="none" stroke="#7690a6"/><text x="${(left+right)/2}" y="285" text-anchor="middle">${xHosts?'Hosts (H)':'Switches (N)'}</text><text transform="translate(17 132) rotate(-90)" text-anchor="middle">${yLabel}</text>`;
 for(const s of series.sort((a,b)=>Number(a.selected)-Number(b.selected))){let d='',started=false;for(const p of s.points){if(p.m.mean==null){started=false;continue}d+=`${started?'L':'M'}${X(p.x)},${Y(p.m.mean)} `;started=true}svg+=`<g opacity="${s.selected?1:0.32}" stroke="${s.color}"><path d="${d}" fill="none" stroke-width="${s.selected?3:1.5}"/>`;
 for(const p of s.points){if(p.m.mean==null)continue;const x=X(p.x),y=Y(p.m.mean),lo=p.m.ci95_low,hi=p.m.ci95_high,label=`${xHosts?'N':'H'}=${s.g}, ${xHosts?'H':'N'}=${p.x}: ${exact(p.m)}`;if(lo!=null&&hi!=null)svg+=`<path d="M${x} ${Y(lo)} V${Y(hi)} M${x-4} ${Y(lo)} H${x+4} M${x-4} ${Y(hi)} H${x+4}" fill="none" stroke-width="1.5"/>`;svg+=`<circle cx="${x}" cy="${y}" r="5" fill="${s.color}" stroke="#07111f" tabindex="0" data-tip="${label}" aria-label="${label}"><title>${label}</title></circle>`}svg+='</g>'}
 return `<section class="panel"><h2>${title}</h2><svg class="plot" viewBox="0 0 ${width} 300" role="img" aria-label="${title}">${svg}</svg><div class="legend">${series.sort((a,b)=>a.g-b.g).map(s=>`<span style="--color:${s.color};opacity:${s.selected?1:.55}"><i></i>${xHosts?'N':'H'}=${s.g}</span>`).join('')}</div><small>Whiskers show 95% CIs; zero-width CIs coincide with the point.${excludeLocal?' N=1 excluded: local switching is not an inter-switch capacity result.':''}${phase==='fault'?' N=1 is n/a because it has no inter-switch links.':''}</small></section>`;
}
function charts(){
 const specs=[{title:'Admitted intents vs H',key:'admitted_intents',phase:'phase_a',xHosts:true,yLabel:'Admitted intents'}, {title:'Rejection % vs H',key:'rejection_rate_pct',phase:'phase_a',xHosts:true,yLabel:'Rejection (%)'}, {title:'Mbit/s per switch vs N',key:'mbps_per_switch',phase:'phase_a',xHosts:false,yLabel:'Mbit/s / switch',excludeLocal:true}, {title:'Fault recovery % vs N',key:'fault_recovery_loop_pct',phase:'fault',xHosts:false,yLabel:'Recovery (%)'}];
 $('tooltip').hidden=true;$('charts').innerHTML=specs.map(chart).join('');
 $('charts').querySelectorAll('[data-tip]').forEach(point=>{function show(e){const tip=$('tooltip');tip.textContent=point.dataset.tip;tip.hidden=false;const box=point.getBoundingClientRect();tip.style.left=Math.max(10,Math.min((e.clientX||box.x)+10,innerWidth-tip.offsetWidth-10))+'px';tip.style.top=Math.max(10,Math.min((e.clientY||box.y)+15,innerHeight-tip.offsetHeight-10))+'px'}point.addEventListener('pointerenter',show);point.addEventListener('pointermove',show);point.addEventListener('focus',show);point.addEventListener('pointerleave',()=>{$('tooltip').hidden=true});point.addEventListener('blur',()=>{$('tooltip').hidden=true})});
}
function live(){
 const cells=data.live[N];if(!cells){$('live').innerHTML='<p class="muted">Control-plane only (no live run for this size)</p>';return}
 const value=(phase,h,key)=>{const m=metric(phase,N,h,key);return `<span title="${exact(m)}">${fmt(m.mean)}</span><span class="ci">${interval(m)}</span>`};
 const rows=Object.keys(cells).sort((a,b)=>a-b).map(h=>`<tr><td>${h}${Number(h)===H?' (selected)':''}</td><td>${value('live',h,'admitted_intents')} / ${fmt(metric('live',N,h,'offered_intents').mean)}</td><td>${value('live',h,'mean_flow_wire_mbps')}</td><td>${value('live',h,'mean_flow_loss_pct')}</td><td>${value('live',h,'ryu_cpu_pct_mean')}</td><td>${value('live',h,'fault_recovery_pct')}</td></tr>`).join('');
 $('live').innerHTML=`<div class="table-wrap"><table><caption>Phase B · selected N=${N} · all measured host counts</caption><thead><tr><th>Hosts</th><th>Admitted / offered</th><th>Mean flow Mbit/s</th><th>Loss %</th><th>Ryu CPU %</th><th>Fault recovery %</th></tr></thead><tbody>${rows}</tbody></table></div>`;
 const burst=data.burst[N];if(burst){const br=Object.keys(burst).sort((a,b)=>a-b).map(h=>{const max=metric('burst',N,h,'max_link_reserved_mbps'),pass=max.mean!=null&&max.mean<=20;return `<tr><td>${h}</td><td>${value('burst',h,'admitted_intents')}</td><td>${value('burst',h,'max_link_reserved_mbps')} / 20 Mbit/s</td><td class="${pass?'pass':'fail'}">${max.mean==null?'n/a':pass?'PASS':'FAIL'}</td></tr>`}).join('');$('live').innerHTML+=`<div class="table-wrap"><table><caption>Burst re-run · N=${N}</caption><thead><tr><th>Hosts</th><th>Admitted</th><th>Max link reserved / capacity</th><th>Reservation check</th></tr></thead><tbody>${br}</tbody></table></div>`}
}
function render(){controls('switches',data.switch_counts,N,'switches');controls('hosts',data.host_counts,H,'hosts');topology();cards();limits();charts();live();postHeight()}
async function init(){try{const response=await fetch('/api/scaling');if(!response.ok){const error=await response.json();throw new Error(error.detail||`HTTP ${response.status}`)}data=await response.json();$('status').hidden=true;$('study').hidden=false;render()}catch(e){$('status').className='error';$('status').textContent='Scaling study unavailable: '+e.message;postHeight()}}
init();
</script></body></html>"""
