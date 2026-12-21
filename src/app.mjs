import { initVersionLabel, readBuildInfo } from './about.mjs';
import { formatTimestamp } from './timestamps.mjs';

initVersionLabel();
const themeChoice = document.createElement('select');
themeChoice.setAttribute('aria-label','Color theme');
for (const [value,label] of [['system','System'],['light','Light'],['dark','Dark']]) {
  themeChoice.add(new Option(label,value));
}
let savedTheme='system';
try { savedTheme=localStorage.getItem('brewforecast.theme') || 'system'; } catch {}
themeChoice.value=['system','light','dark'].includes(savedTheme)?savedTheme:'system';
document.documentElement.dataset.theme=themeChoice.value;
themeChoice.addEventListener('change',()=>{
  document.documentElement.dataset.theme=themeChoice.value;
  try { localStorage.setItem('brewforecast.theme',themeChoice.value); } catch {}
});
const themeLabel=document.createElement('label');
themeLabel.className='theme-picker';
themeLabel.append('Theme',themeChoice);
document.querySelector('.topbar').append(themeLabel);
const main = document.querySelector('#main');
const el = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
};
const text = (tag, value) => el(tag, { textContent: String(value ?? '—') });
const volumeUnits={l:{factor:1000,label:'L',name:'Liters'},bbl:{factor:117347.765,label:'bbl',name:'US beer barrels'},sixtel:{factor:19557.9608333333,label:'sixtels',name:'Sixtel equivalents'}};
let volumeUnit='l';
try {const saved=localStorage.getItem('brewforecast.volumeUnit');if(Object.hasOwn(volumeUnits,saved))volumeUnit=saved;} catch {}
const volumeChoice=el('select',{ariaLabel:'Volume display units'},...Object.entries(volumeUnits).map(([key,unit])=>el('option',{value:key,textContent:unit.name})));
volumeChoice.value=volumeUnit;
const volumeLabel=el('label',{className:'theme-picker'},'Volumes',volumeChoice);
document.querySelector('.topbar').append(volumeLabel);
volumeChoice.addEventListener('change',()=>{
  volumeUnit=volumeChoice.value;
  try {localStorage.setItem('brewforecast.volumeUnit',volumeUnit);}catch {}
  if(readBuildInfo()?.edition!=='offline'&&location.protocol!=='file:')render(current);
});
const displayVolume=value=>value/volumeUnits[volumeUnit].factor;
const volumeSymbol=()=>volumeUnits[volumeUnit].label;
const formatVolume=value=>value==null?'Not counted':!Number.isFinite(value)?'Unavailable':displayVolume(value).toFixed(2)+' '+volumeSymbol();
const status = el('p', { role: 'status', className: 'notice' });
const panel = el('section', { className: 'workspace' });
let current = 'Overview';
let historyTab='overview';
let generation = 0;

async function api(path, method = 'GET', body) {
  const response = await fetch('/api/' + path, {
    method, cache: 'no-store',
    headers: body === undefined ? {} : {'Content-Type':'application/json', 'X-BrewForecast-Request':'1'},
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === 'string' ? error.detail : response.status === 429 ? 'Manual sync cooldown is active. Try again after five minutes.' : 'Request failed (' + response.status + ')');
  }
  return response.json();
}

function table(headers, rows) {
  const head = el('thead', {}, el('tr', {}, ...headers.map(h => text('th', h))));
  const body = el('tbody', {}, ...rows.map(row => el('tr', {}, ...row.map(v => el('td', {}, v instanceof Node ? v : String(v ?? '—'))))));
  return el('div', {className:'table-wrap'}, el('table', {}, head, body));
}

function detailTable(label,headers,rows) {
  return el('details',{className:'editor detail-table'},text('summary',label+' ('+rows.length+')'),table(headers,rows));
}

function field(label, name, type = 'text', value = '', options = []) {
  const input = type === 'select'
    ? el('select', {name}, ...options.map(([v, label]) => el('option', {value:String(v), textContent:label})))
    : el('input', {name, type, required:type !== 'checkbox', step:type === 'number' ? '1' : undefined});
  if (type === 'checkbox') input.checked = Boolean(value);
  else input.value = String(value ?? '');
  input.setAttribute('aria-label', label);
  return el('label', {}, text('span', label), input);
}

function form(title, fields, submit, handler, {feedback=null, afterSave=null}={}) {
  const button = el('button', {type:'submit', textContent:submit, className:'primary'});
  const node = el('form', {className:'editor'}, text('h3', title), el('div', {className:'fields'}, ...fields), button);
  node.addEventListener('submit', async event => {
    event.preventDefault();
    button.disabled = true;
    const message=value=>{status.textContent=value;if(feedback)feedback.textContent=value;};
    message('Saving…');
    try {
      await handler(node.elements);
      if(afterSave) await afterSave();
      else await render(current, true);
      message('Saved.');
    } catch (error) {
      message(error.message);
    } finally {
      button.disabled = false;
    }
  });
  return node;
}

const stockChoices = [['draft','Draft / kegs'],['can','Cans']];
const beerFields = b => [
  field('Name','name','text',b.name), field('Style','style','text',b.style),
  field('Keg volume (mL)','keg_ml','number',b.keg_ml ?? 19558),
  field('Draft loss (%)','loss','number',(b.loss_bps ?? 400)/100),
  field('Production lead (days)','lead_days','number',b.lead_days ?? 21),
  field('Safety buffer (days)','safety_days','number',b.safety_days ?? 7),
  field('Batch yield (mL)','batch_yield_ml','number',b.batch_yield_ml ?? 0),
  field('Active','active','checkbox',b.active ?? true),
  field('Supply type','supply_type','select',b.supply_type ?? 'house_brewed',[['house_brewed','House brewed'],['purchased','Purchased']]),
  field('Supplier','supplier','text',b.supplier ?? ''),
  field('Purchase lead (days)','purchase_lead_days','number',b.purchase_lead_days ?? 7),
  field('Draft / kegs','draft_enabled','checkbox',b.draft_enabled ?? true),
  field('Cans','can_enabled','checkbox',b.can_enabled ?? true),
  field('Can inventory method','can_inventory_mode','select',b.can_inventory_mode ?? 'separate',[['separate','Separate packaged stock'],['on_demand','Can on demand from kegs']]),
  field('Can volume (mL)','can_ml','number',b.can_ml ?? 355),
  field('Canning loss (%)','can_loss','number',(b.can_loss_bps ?? 0)/100),
];
function beerPayload(f) {
  return {name:f.name.value.trim(), style:f.style.value.trim(), keg_ml:Number(f.keg_ml.value),
    loss_bps:Math.round(Number(f.loss.value)*100), lead_days:Number(f.lead_days.value),
    safety_days:Number(f.safety_days.value), batch_yield_ml:Number(f.batch_yield_ml.value), active:f.active.checked,
    supply_type:f.supply_type.value, supplier:f.supplier.value.trim(), purchase_lead_days:Number(f.purchase_lead_days.value),
    draft_enabled:f.draft_enabled.checked, can_enabled:f.can_enabled.checked,
    can_inventory_mode:f.can_inventory_mode.value, can_ml:Number(f.can_ml.value),
    can_loss_bps:Math.round(Number(f.can_loss.value)*100)};
}
const beerEditor = b => {
  const fields = beerFields(b);
  fields[1].querySelector('input').required = false;
  fields[3].querySelector('input').step = '0.01';
  fields[9].querySelector('input').required = false;
  let preview = null;
  const node = form(b.id ? 'Edit ' + b.name : 'Add beer', fields, 'Save beer', async f => {
    const replacement = beerPayload(f);
    if (preview && f.confirm_counts.checked) {
      return api('beers/'+b.id+'/reconciliation','POST',{
        replacement, expected:preview.expected, draft_ml:Number(f.reconcile_draft.value),
        can_ml:Number(f.reconcile_can.value), reason:f.reconcile_reason.value.trim(),
        confirm_physical_counts:true
      });
    }
    return api('beers' + (b.id ? '/' + b.id : ''), b.id ? 'PUT' : 'POST', replacement);
  });
  if (b.id) {
    const counts = el('fieldset',{hidden:true},text('legend','Confirm physical inventory'),
      text('p','Count physical stock now. Enter zero for retired pools. Existing inventory history is retained.'),
      field('Actual keg stock (mL)','reconcile_draft','number',''),
      field('Actual packaged stock (mL)','reconcile_can','number',''),
      field('Reconciliation reason','reconcile_reason','text',''),
      field('Confirm physical counts','confirm_counts','checkbox',false));
    const summary = text('p','');
    const review = el('button',{type:'button',textContent:'Preview inventory reconciliation'});
    node.insertBefore(review,node.lastChild);
    node.insertBefore(summary,node.lastChild);
    node.insertBefore(counts,node.lastChild);
    for (const input of counts.querySelectorAll('input')) input.disabled=true;
    review.addEventListener('click',async()=>{
      review.disabled=true;
      try {
        preview=await api('beers/'+b.id+'/reconciliation');
        summary.textContent='Current calculated stock: '+preview.stocks.map(s=>s.stock_type+': '+formatVolume(s.volume_ml)).join(' · ')+
          '. Mappings: '+preview.mappings.length+' · Active batches: '+preview.batches.filter(x=>!['completed','cancelled'].includes(x.status)).length;
        counts.hidden=false;
        for(const input of counts.querySelectorAll('input')) input.disabled=false;
        node.elements.confirm_counts.checked=false;
      } catch(error) { status.textContent=error.message; }
      finally { review.disabled=false; }
    });
  }
  const f = node.elements;
  f.can_loss.step = '0.01';
  const refresh = () => {
    const purchased = f.supply_type.value === 'purchased';
    const cans = f.can_enabled.checked;
    if (purchased || !cans) f.can_inventory_mode.value = 'separate';
    const demand = cans && f.can_inventory_mode.value === 'on_demand';
    const keg = f.draft_enabled.checked || demand;
    const show = (name, visible) => {
      const label = f[name].closest('label');
      label.hidden = !visible;
      label.style.display = visible ? '' : 'none';
      f[name].disabled = !visible;
    };
    for (const key of ['keg_ml','loss']) show(key,keg);
    for (const key of ['lead_days','batch_yield_ml']) show(key,!purchased);
    for (const key of ['supplier','purchase_lead_days']) show(key,purchased);
    show('can_inventory_mode',cans && !purchased);
    show('can_ml',cans);
    show('can_loss',demand);
    f.draft_enabled.setCustomValidity(!f.draft_enabled.checked && !cans ? 'Enable at least one sales format' : '');
  };
  for (const key of ['supply_type','draft_enabled','can_enabled','can_inventory_mode']) f[key].addEventListener('change',refresh);
  refresh();
  return node;
};

function manualSyncControl(worker) {
  const feedback=el('p',{ariaLive:'polite'});
  const available=worker.state==='running'&&Boolean(worker.jobs?.['POS sync']);
  const syncButton=el('button',{type:'button',textContent:'Sync Now',disabled:!available});
  const refresh=el('button',{type:'button',textContent:'Refresh sync status'});
  const show=data=>{
    feedback.textContent='Manual sync: '+data.state+
      (data.finished_at?' · Finished '+formatTimestamp(data.finished_at):'')+
      (data.requested_at?' · Requested '+formatTimestamp(data.requested_at):'');
    syncButton.disabled=!available||['queued','running'].includes(data.state);
  };
  const load=async()=>{
    try {show(await api('pos/manual-sync'));}
    catch(error){feedback.textContent=error.message;}
  };
  refresh.addEventListener('click',load);
  syncButton.addEventListener('click',async()=>{
    syncButton.disabled=true;
    try {show(await api('pos/manual-sync','POST',{}));}
    catch(error){feedback.textContent=error.message;syncButton.disabled=!available;}
  });
  load();
  return el('section',{className:'editor'},text('h3','Manual POS synchronization'),
    text('p','Requests run through the background worker. Five-minute cooldown after completion.'),
    syncButton,refresh,feedback);
}

async function overview() {
  const [forecast, stock, batches, history, worker] = await Promise.all([
    api('forecasts'),api('inventory'),api('production/batches'),api('history/monthly/unified'),api('worker/status')
  ]);
  const currentMonth=forecast.as_of.slice(0,7)+'-01';
  const month=history.rows.find(r=>r.month===currentMonth);
  const previous=history.rows.filter(r=>r.month<currentMonth&&['complete','reconciled'].includes(r.status)).at(-1);
  const groups=['draft','can'].map(type=>{
    const rows=stock.stocks.filter(r=>r.stock_type===type&&r.physical_pool!==false);
    const known=rows.filter(r=>r.volume_ml!=null);
    return [type, known.length?formatVolume(known.reduce((sum,r)=>sum+r.volume_ml,0)):'Not counted',
      known.length+' of '+rows.length+' stock records counted'];
  });
  const due=forecast.forecasts.filter(r=>r.status==='brew_now');
  const active=batches.filter(b=>!['completed','cancelled'].includes(b.status));
  const sync=worker.jobs?.['POS sync'];
  const salesCard=el('article',{className:'command-kpi dashboard-sales-kpi'},
    text('h3','Current month observed sales'),text('strong',month?formatVolume(month.total_ml):'No observations'),
    text('p',month?month.month.slice(0,7)+' · '+month.source+' · '+month.status:'No current-month record; not a confirmed zero'),
    el('div',{className:'previous-month-sales'},text('small','Last complete month'+(previous?' · '+previous.month.slice(0,7):'')),
      text('span',previous?formatVolume(previous.total_ml):'Unavailable')));
  const urgentCard=el('article',{className:'command-kpi supply-urgent-kpi '+(due.length?'has-urgent':'no-urgent')},
    text('h3','Urgent supply recommendations'),text('strong',String(due.length)),
    text('p',due.length?'Action required: brew or order now':'No urgent modeled recommendations'),
    el('button',{type:'button',className:'command-action',textContent:'View supply priorities',onclick:()=>{
      priorities.scrollIntoView({block:'start'});
      priorities.querySelector('h3').setAttribute('tabindex','-1');
      priorities.querySelector('h3').focus();
    }}));
  const cards=[
    ...groups.map(([type,volume,note])=>[type==='draft'?'Draft inventory':'Can inventory',volume,note]),
    ['Active production batches',String(active.length),'Planned and in progress']
  ];
  const kpis=el('div',{className:'command-kpis dashboard-kpis'},urgentCard,salesCard,...cards.map(([label,value,detail])=>el('article',{className:'command-kpi'},text('h3',label),el('strong',{textContent:value}),text('p',detail))));
  const priorities=el('section',{className:'command-panel command-priorities'},text('h3','Supply priorities'),
    ...(due.length?due.map(r=>el('article',{className:'priority-row'},el('div',{},text('strong',r.name+' · '+r.stock_type),text('p','Projected stockout: '+(r.stockout_date??'Unavailable')+' · Supply by: '+(r.brew_date??'Unavailable')),text('p',r.provisional?'Provisional':'History may be partial')),text('span',r.supply_type==='purchased'?'Order now':'Brew now'))):[text('p','No urgent modeled stock types; insufficient history does not imply adequate stock.')]),
    el('details',{},text('summary','Supply details'),table(['Beer','Stock type','Stockout','Supply by','Confidence'],due.map(r=>[r.name,r.stock_type,r.stockout_date,r.brew_date,r.provisional?'Provisional':'History may be partial']))));
  const rows=history.rows.filter(r=>r.month<currentMonth&&['complete','reconciled'].includes(r.status)&&Number.isFinite(r.total_ml)).slice(-12);
  const sales=el('section',{className:'command-panel'},text('h3','Monthly sales trend'),text('p','Complete reported months only; current partial month excluded.'),
    ...(rows.length?[forecastGraph([{label:'Observed monthly volume',points:rows.map(r=>({date:r.month,value:displayVolume(r.total_ml)}))}],volumeSymbol(),Math.max(1,Math.round((Date.parse(rows.at(-1).month)-Date.parse(rows[0].month))/86400000)+1),{monthly:true})]:[text('p','No complete monthly sales history.')]));
  return [text('h2','Brewery overview'),text('p','As of '+forecast.as_of+' · Costa Rica calendar. Volumes in '+volumeSymbol()+'; sales and physical inventory are independent.'),dashboardSupply(forecast.forecasts,forecast),kpis,priorities,sales,
    el('details',{className:'command-panel',open:true},text('summary','POS synchronization and diagnostics'),
      text('p','Last successful POS sync: '+formatTimestamp(history.last_successful_sync)),
      text('p','POS worker status: '+(sync?(sync.consecutive_failures?'Failures: '+sync.consecutive_failures:'No recorded consecutive failures'):'Unavailable')+' · '+(worker.state||'Unknown')),
      text('p',forecast.stale_sales?'Stale or missing receipt watermark':'Receipt watermark current; completeness not implied'),manualSyncControl(worker),
      text('p',forecast.unmapped_variants.length+' unmapped POS variants · '+forecast.invalid_receipt_count+' invalid receipts'))];
}

function provisionalCause(forecast) {
  const causes=[...(forecast.stale_sales?['stale POS sales']:[]),
    ...(forecast.unmapped_variants?.length?[forecast.unmapped_variants.length+' unmapped POS variants']:[]),
    ...(forecast.invalid_receipt_count?[forecast.invalid_receipt_count+' invalid receipts']:[])];
  return causes.length?causes.join(', '):'incomplete sales or mappings';
}

function dashboardSupply(rows, forecast) {
  const pools=rows.filter(r=>r.physical_pool!==false);
  const selected=new Set(pools);
  const horizon=field('Supply projection horizon','horizon','select',90,[[30,'30 days'],[60,'60 days'],[90,'90 days'],[180,'180 days']]);
  const output=el('div',{});
  const cause=provisionalCause(forecast);
  const draw=()=>{
    const days=Number(horizon.querySelector('select').value);
    const active=pools.filter(r=>selected.has(r));
    const known=active.filter(r=>Number.isFinite(r.stock_ml));
    const projected=known.filter(r=>r.depletion_trajectory?.length);
    const flat=known.filter(r=>!r.depletion_trajectory?.length);
    const series=projected.map(r=>({label:r.name+' · '+(r.shared_keg_inventory?'Shared keg stock':r.stock_type)+(r.provisional?' (provisional)':''),
      colorIndex:pools.indexOf(r),dashed:Boolean(r.provisional),
      points:r.depletion_trajectory.slice(0,days).map(p=>({date:p.date,value:displayVolume(p.closing_ml)}))}));
    const reason=r=>(r.forecast?'Projection unavailable':'Insufficient sales history')+(r.provisional?' · provisional: '+cause:'');
    output.replaceChildren(text('p',active.length+' selected physical pools · '+known.length+' counted · '+projected.length+' projected'),
      ...(series.length?[text('p','Projected daily closing stock without scheduled arrivals. Dashed lines are provisional ('+cause+'). Unknown stock is not zero.'),
        forecastGraph(series,volumeSymbol(),days,{interactive:true,label:'Selected beer supply projection',calendar:true})]:[]),
      ...(flat.length?[text('h4',series.length?'Counted stock without a projection':'No projections available'),
        el('div',{className:'unprojected-supply'},table(['Beer','Current stock','Why no projection'],
          flat.map(r=>[r.name+' · '+(r.shared_keg_inventory?'Shared keg stock':r.stock_type),formatVolume(r.stock_ml),reason(r)])))]:[]),
      ...(known.length?[]:[text('p','No counted supply available for the selected pools.')]));
  };
  const cards=beerCommandCards(pools,null,{selected,onChange:draw});
  horizon.addEventListener('change',draw);draw();
  return el('section',{className:'command-section'},el('section',{className:'command-panel dashboard-supply'},text('h3','Beer supply projection'),horizon,output),cards);
}

function beerCommandCards(rows, onRecord = null, selection = null) {
  const counted=f=>Number.isFinite(f.stock_ml);
  const ordered=[...rows].sort((a,b)=>Number(counted(b))-Number(counted(a))||Number(b.status==='brew_now')-Number(a.status==='brew_now')||(a.stockout_date??'9999').localeCompare(b.stockout_date??'9999'));
  const chart=el('section',{className:'command-panel command-selected',hidden:true});
  const cards=el('div',{className:'command-beers compact-beers'});
  const pending=el('div',{className:'uncounted-pools'});
  const buttons=[];
  const supply=f=>f.supply_type==='purchased'?'Purchased beer':['brewed','house_brewed'].includes(f.supply_type)?'House production':'Supply type not confirmed';
  const select=(f,index)=>{
    buttons.forEach((b,i)=>b.setAttribute('aria-pressed',String(i===index)));
    chart.hidden=false;
    chart.replaceChildren(text('h3',f.name+' · Depletion forecast'),
      text('p',(f.supply_type==='purchased'?'Order by: ':'Brew by: ')+(f.brew_date??'Unavailable')+' · '+supply(f)+(f.provisional?' · Provisional forecast':'')),
      ...(onRecord?[el('button',{type:'button',className:'command-action',textContent:'Record stock count',onclick:()=>onRecord(f)})]:[]),depletionChart(f));
  };
  ordered.forEach((f,index)=>{
    const draft=f.stock_type==='draft';
    const divisor=draft?f.keg_ml:f.can_ml;
    const label=f.shared_keg_inventory?'Shared draft / on-demand cans':draft?'Draft':'Packaged cans';
    const known=counted(f);
    const quantity=known?(Number.isFinite(divisor)&&divisor>0?(f.stock_ml/divisor).toFixed(draft?1:0)+(draft?' sixtels':' cans equivalent'):formatVolume(f.stock_ml)):'Not counted';
    const state=!known?'unknown':f.stock_ml<0||f.status==='brew_now'?'critical':f.provisional||!Number.isFinite(f.days_remaining)?'unknown':'modeled';
    const days=Number.isFinite(f.days_remaining)?Number(f.days_remaining.toFixed(1))+' days':'Days unavailable';
    const button=el('button',{type:'button',className:known?'command-beer compact-beer '+state:'uncounted-pool',ariaPressed:String(selection?.selected.has(f)??false),ariaLabel:'Select '+f.name+' '+label},
      ...(known?[el('span',{className:'command-beer-copy'},text('strong',f.name),text('small',label),text('b',quantity),
        text('small',days),text('small',state==='critical'?'Action required':f.provisional?'Provisional':!Number.isFinite(f.days_remaining)?'Forecast unavailable':'Modeled forecast'),
        ...(f.supply_type==='purchased'?[text('small','Purchased beer')]:[]))]:
        [el('span',{},text('strong',f.name),text('small',label)),text('small','Not counted · Days unavailable')]));
    button.addEventListener('click',()=>{
      if(selection){
        if(selection.selected.has(f))selection.selected.delete(f);else selection.selected.add(f);
        button.setAttribute('aria-pressed',String(selection.selected.has(f)));
        selection.onChange();
      }else select(f,index);
    });
    buttons.push(button);
    (known?cards:pending).append(button);
  });
  const countedTotal=cards.childElementCount, unknownTotal=pending.childElementCount;
  const missing=el('details',{className:'editor uncounted-section'},text('summary',unknownTotal+' uncounted stock '+(unknownTotal===1?'pool':'pools')),
    text('p','No physical count recorded. Expand and select a pool to inspect details'+(onRecord?' or record a count.':'. Use Inventory to record counts.') ),pending);
  if(countedTotal&&!selection)select(ordered[0],0);
  return el('section',{className:'command-section'},text('h3','Beer inventory & depletion'),
    text('p',countedTotal+' counted stock '+(countedTotal===1?'pool':'pools')+' · '+unknownTotal+' uncounted. '+(selection?'Select or deselect pools to update the supply chart.':'Select a pool to inspect its forecast.')),
    ...(countedTotal?[cards]:[text('p',ordered.length?'No counted stock pools. Expand the uncounted list to select a pool.':'No beer stock pools available.')]),
    ...(unknownTotal?[missing]:[]),...(selection?[]:[chart]));
}

function forecastGraph(series, unit, horizon, {monthly=false, label=null, interactive=monthly, calendar=false}={}) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('viewBox','0 0 680 240');
  svg.setAttribute('role',interactive?'group':'img');
  svg.setAttribute('aria-label',label??(monthly?'Monthly observed sales in '+unit:'Projected physical stock, demand and reorder levels'));
  svg.style.width='100%';
  const node=(tag,attrs={},label='')=>{
    const n=document.createElementNS(svg.namespaceURI,tag);
    for(const [key,value] of Object.entries(attrs)) n.setAttribute(key,String(value));
    if(label) n.textContent=label;
    return n;
  };
  const valid=series.flatMap(s=>s.points.map(p=>p.value)).filter(Number.isFinite);
  const max=Math.max(1,...valid), min=Math.min(0,...valid);
  const dates=series.flatMap(s=>s.points).map(p=>p.date).filter(Boolean).sort();
  const firstDate=dates[0];
  const monthIndex=date=>Number(date.slice(0,4))*12+Number(date.slice(5,7))-1;
  const span=monthly?monthIndex(dates.at(-1))-monthIndex(firstDate):horizon-1;
  const x=i=>58+i*602/Math.max(1,span);
  const offset=(p,j)=>firstDate&&p.date?(monthly?monthIndex(p.date)-monthIndex(firstDate):Math.round((Date.parse(p.date)-Date.parse(firstDate))/86400000)):j;
  const monthLabel=(date,full=false)=>new Intl.DateTimeFormat('en-US',{month:full?'long':'short',...(full||dates[0]?.slice(0,4)!==dates.at(-1)?.slice(0,4)?{year:full?'numeric':'2-digit'}:{}),timeZone:'UTC'}).format(new Date(date+'T00:00:00Z'));
  const tooltip=el('div',{className:'chart-point-tooltip',role:'tooltip',hidden:true});
  const plot=el('div',{className:'chart-plot'},svg,tooltip);
  const targets=[];
  let pinned=null;
  function reveal(target){
    tooltip.textContent=target.label;
    tooltip.hidden=false;
    const bounds=plot.getBoundingClientRect(), point=target.dot.getBoundingClientRect();
    tooltip.style.left=Math.max(0,Math.min(bounds.width-tooltip.offsetWidth,point.left-bounds.left+point.width/2-tooltip.offsetWidth/2))+'px';
    tooltip.style.top=Math.max(0,point.top-bounds.top-tooltip.offsetHeight-8)+'px';
  }
  function dismiss(){tooltip.hidden=true;pinned=null;}
  const y=v=>16+(max-v)*184/(max-min);
  for(let i=0;i<=4;i++){
    const v=min+(max-min)*i/4;
    svg.append(node('line',{x1:58,x2:660,y1:y(v),y2:y(v),stroke:'currentColor','stroke-opacity':.18}),
      node('text',{x:54,y:y(v)+4,'text-anchor':'end','font-size':11,fill:'currentColor'},v.toFixed(1)));
  }
  const colors=['#2563eb','#d97706','#059669','#9333ea','#dc2626','#0891b2'];
  const legend=el('div',{className:'fields'});
  series.forEach((s,i)=>{
    const color=colors[(s.colorIndex??i)%colors.length];
    const key=text('span',(i+1)+'. '+s.label+(s.dashed?' (dashed)':''));
    key.style.borderLeft='4px solid '+color;key.style.paddingLeft='0.5rem';legend.append(key);
    let segment=[];
    const flush=()=>{
      if(segment.length)svg.append(node('polyline',{points:segment.join(' '),fill:'none',stroke:color,
        'pointer-events':'none','stroke-width':2.5,'stroke-dasharray':s.dashed?'5 4':'none'}));
      segment=[];
    };
    s.points.forEach((p,j)=>{
      if(!Number.isFinite(p.value)){flush();return;}
      const day=offset(p,j);
      if(monthly&&j>0&&day-offset(s.points[j-1],j-1)>1)flush();
      segment.push(x(day)+','+y(p.value));
      const dot=node('circle',{cx:x(day),cy:y(p.value),r:3,fill:color});
      const label=s.label+' · '+(monthly?monthLabel(p.date,true):p.date)+' · '+p.value.toFixed(2)+' '+unit;
      if(!interactive)dot.append(node('title',{},label));
      if(interactive){
        const hit=node('circle',{cx:x(day),cy:y(p.value),r:9,fill:'transparent',stroke:'transparent',tabindex:0,role:'button','aria-label':label,class:'chart-point'});
        const target={dot:hit,label};targets.push(target);
        hit.addEventListener('pointerenter',()=>reveal(target));
        hit.addEventListener('pointerleave',()=>{if(pinned)reveal(pinned);else if(document.activeElement!==hit)tooltip.hidden=true;});
        hit.addEventListener('focus',()=>reveal(target));
        hit.addEventListener('blur',()=>{if(pinned)reveal(pinned);else tooltip.hidden=true;});
        hit.addEventListener('click',()=>{if(pinned===target)dismiss();else{pinned=target;reveal(target);}});
        hit.addEventListener('keydown',event=>{
          if(event.key==='Escape'){dismiss();event.preventDefault();}
          if(event.key==='Enter'||event.key===' '){event.preventDefault();hit.dispatchEvent(new Event('click'));}
        });
      }
      svg.append(dot);
    });
    flush();
  });
  if(monthly){
    // Stagger adjacent labels, keeping full dates on every interactive point.
    const stride=Math.max(1,Math.ceil(span/20));
    const ticks=Array.from({length:Math.floor(span/stride)+1},(_,i)=>i*stride);
    if(ticks.at(-1)!==span)ticks.push(span);
    ticks.forEach((i,index)=>{
      const d=new Date(Date.UTC(Number(firstDate.slice(0,4)),Number(firstDate.slice(5,7))-1+i,1)).toISOString().slice(0,10);
      svg.append(node('text',{class:'chart-month-tick',x:x(i),y:218+(index%2)*14,fill:'currentColor','text-anchor':i===0?'start':i===span?'end':'middle','font-size':10},monthLabel(d)));
    });
  }else svg.append(node('text',{x:58,y:222,fill:'currentColor','font-size':11},calendar?firstDate:'Day 1'),
    node('text',{x:660,y:222,fill:'currentColor','text-anchor':'end','font-size':11},calendar?new Date(Date.parse(firstDate)+(horizon-1)*86400000).toISOString().slice(0,10):'Day '+horizon));
  if(interactive)svg.append(...targets.map(t=>t.dot));
  return el('div',{},plot,legend,el('details',{},text('summary','Chart data table'),
    ...series.map(s=>el('section',{},text('h5',s.label),table(['Date',unit],s.points.map(p=>[p.date,Number.isFinite(p.value)?p.value.toFixed(2):'Unavailable']))))));
}

function depletionChart(f) {
  const baseline=f.depletion_trajectory??[], conditional=f.conditional_trajectory??[];
  if(!baseline.length) return text('p','Stock trajectory unavailable: count or demand history missing.');
  const horizon=field('Projection horizon','horizon','select',90,[[30,'30 days'],[60,'60 days'],[90,'90 days'],[180,'180 days']]);
  const units=field('Projection units','units','select',volumeUnit, [['l','Liters'],['bbl','US beer barrels (bbl)'],['sixtel','Standard sixtel equivalents'],...(f.stock_type==='draft'&&f.keg_ml?[['keg','Sixtel equivalents']]:f.can_ml?[['can','Can equivalents']]:[])]);
  const output=el('div',{});
  const draw=()=>{
    const days=Number(horizon.querySelector('select').value), unit=units.querySelector('select').value;
    const factor=unit==='keg'?f.keg_ml:unit==='can'?f.can_ml:volumeUnits[unit].factor;
    const points=p=>p.slice(0,days).map(d=>({date:d.date,value:d.closing_ml/factor}));
    const series=[{label:'Without scheduled supply',points:points(baseline)},
      {label:'With scheduled supply',points:points(conditional),dashed:true}];
    if(f.reorder_ml!=null)series.push({label:'Reorder threshold',dashed:true,
      points:baseline.slice(0,days).map(d=>({date:d.date,value:f.reorder_ml/factor}))});
    output.replaceChildren(forecastGraph(series,volumeUnits[unit]?.label??unit,days),
      text('p','First stockout: '+(f.stockout_date??'Unavailable')+' · '+(f.supply_type==='purchased'?'Order by: ':'Brew by: ')+(f.brew_date??'Unavailable')),
      ...conditional.slice(0,days).filter(p=>p.arrival_ml>0).map(p=>text('p','Conditional arrival: '+p.date+' · '+formatVolume(p.arrival_ml))));
  };
  horizon.addEventListener('change',draw);units.addEventListener('change',draw);draw();
  const history=f.historical_demand??[];
  return el('section',{},text('h4','Daily stock projection'),text('p','Closing balances stop at first depletion. Scheduled supply is conditional, not inventory.'),
    horizon,units,output,...(history.length?[el('details',{},text('summary','Observed historical demand'),
      forecastGraph([{label:'Observed demand',points:history.map(p=>({date:p.date,value:displayVolume(p.volume_ml)}))}],volumeSymbol(),Math.max(history.length,Math.round((Date.parse(history.at(-1).date)-Date.parse(history[0].date))/86400000)+1)))]:[]));
}

function breweryForecast(rows) {
  const selected=rows.map(r=>({row:r,checkbox:el('input',{type:'checkbox',checked:true})}));
  const horizon=field('Brewery projection horizon','horizon','select',90,[[30,'30 days'],[60,'60 days'],[90,'90 days'],[180,'180 days']]);
  const output=el('div',{});
  const draw=()=>{
    const days=Number(horizon.querySelector('select').value);
    const active=selected.filter(s=>s.checkbox.checked).map(s=>s.row);
    const known=active.filter(r=>r.stock_ml!=null);
    const modeled=active.filter(r=>!r.provisional&&r.depletion_trajectory?.length);
    const series=modeled.map(r=>({label:r.name+' · '+r.stock_type,
      points:r.depletion_trajectory.slice(0,days).map(p=>({date:p.date,value:displayVolume(p.closing_ml)}))}));
    const aggregate=[];
    for(let i=0;i<days&&active.length;i++){
      const points=active.map(r=>r.depletion_trajectory?.[i]);
      if(modeled.length!==active.length||points.some(p=>!p)||points.some(p=>p.date!==points[0].date))break;
      aggregate.push({date:points[0].date,value:points.reduce((sum,p)=>sum+displayVolume(p.closing_ml),0)});
    }
    if(aggregate.length)series.push({label:'Combined selected pools',points:aggregate,dashed:true});
    output.replaceChildren(text('p',known.length+' of '+active.length+' physical pools counted · '+modeled.length+' comparable non-provisional projections'),
      text('p','Counted physical volume: '+(known.length?formatVolume(known.reduce((sum,r)=>sum+r.stock_ml,0)):'Unavailable')),
      text('p',modeled.length===active.length&&aggregate.length?'Aggregate stops when any selected projection ends.':'Incomplete aggregate coverage: unknown, stale or insufficient projections are not zero.'),
      ...(series.length?[forecastGraph(series,volumeSymbol(),days)]:[text('p','No comparable projections available.')]),
      table(['Beer / pool','Stockout priority','Supply deadline','Data quality'],[...active].sort((a,b)=>(a.stockout_date??'9999').localeCompare(b.stockout_date??'9999')).map(r=>[
        r.name+' · '+r.stock_type,r.stockout_date??'Unavailable',r.brew_date??'Unavailable',r.provisional?'Provisional':r.stock_ml==null?'Not counted':!r.forecast?'Insufficient history':'Modeled'])));
  };
  for(const s of selected)s.checkbox.addEventListener('change',draw);
  horizon.addEventListener('change',draw);draw();
  return el('section',{className:'editor'},text('h3','Brewery-wide forecast'),horizon,
    el('div',{className:'fields'},...selected.map(s=>el('label',{},s.checkbox,text('span',s.row.name+' · '+s.row.stock_type)))),output);
}

function demandAccuracy(forecasts) {
  const content=el('div',{});
  const notice=el('p',{role:'status'});
  const load=el('button',{type:'button',textContent:'Load / refresh demand accuracy'});
  const percent=value=>Number.isFinite(value)?value.toFixed(1)+'%':'Unavailable';
  load.addEventListener('click',async()=>{
    load.disabled=true;
    notice.textContent='Evaluating historical forecast windows…';
    try {
      const report=await api('forecast/backtests');
      const pools=report.forecasts;
      if(!pools.length){
        content.replaceChildren(text('p','No eligible beer pools.'));
        notice.textContent='No forecasts to evaluate.';
        return;
      }
      const pool=field('Accuracy beer / pool','pool','select','0',pools.map((r,i)=>{
        const beer=forecasts.find(f=>f.beer_id===r.beer_id&&f.stock_type===r.stock_type);
        return [i,(beer?.name??'Beer '+r.beer_id)+' · '+r.stock_type];
      }));
      const horizon=field('Accuracy horizon','horizon','select','30',[7,14,30,60,90,180].map(d=>[d,d+' days']));
      const output=el('div',{});
      function draw(){
        const selected=pools[Number(pool.querySelector('select').value)];
        const profile=selected.horizons[horizon.querySelector('select').value];
        const uncertainty=profile?.uncertainty;
        const nodes=[text('p',selected.provisional?'Data provisional: sales or mappings incomplete.':'Historical availability may be incomplete.'),
          text('p','Complete held-out windows: '+(profile?.evaluation_windows??0))];
        if(profile?.models){
          nodes.push(text('p','Lowest historical MAE: '+profile.preferred_model.replaceAll('_',' ')),
            table(['Model','MAE','RMSE','WAPE','Bias'],Object.entries(profile.models).map(([name,m])=>[
              name.replaceAll('_',' '),formatVolume(m.mae_ml),formatVolume(m.rmse_ml),percent(m.wape_pct),formatVolume(m.bias_ml)])));
        }else nodes.push(text('p','Insufficient comparable history for model evaluation.'));
        if(uncertainty?.scenarios){
          const band=uncertainty.scenarios;
          nodes.push(text('h4','Qualified baseline demand scenarios'),
            table(['Low (P10)','Median (P50)','High (P90)'],[[formatVolume(band.p10_ml),formatVolume(band.p50_ml),formatVolume(band.p90_ml)]]),
            text('p','Observed interval coverage: '+percent(uncertainty.observed_interval_coverage_pct)+' across '+uncertainty.coverage_windows+' held-out windows.'),
            text('p','Empirical stock pressure without incoming supply: '+percent(uncertainty.stock_pressure_pct)+'. Not a calibrated stockout probability.'));
        }else nodes.push(text('p','Insufficient comparable residual history for demand scenarios.'));
        if(profile?.windows?.length){
          const windows=profile.windows;
          const methods=Object.keys(windows[0].predictions_ml);
          nodes.push(detailTable('Historical window drilldown',['Start','End (exclusive)','Actual',...methods.map(m=>m.replaceAll('_',' '))],
            windows.map(w=>[w.origin,w.end_exclusive,formatVolume(w.actual_ml),...methods.map(m=>formatVolume(w.predictions_ml[m]))])));
        }
        output.replaceChildren(...nodes);
      }
      pool.addEventListener('change',draw);horizon.addEventListener('change',draw);
      content.replaceChildren(el('div',{className:'fields'},pool,horizon),output);
      draw();
      notice.textContent='As of '+report.as_of+(report.stale_sales?' · POS data stale':'');
    }catch(error){
      content.replaceChildren();
      notice.textContent=error.message;
    }finally{load.disabled=false;}
  });
  return el('details',{className:'editor'},text('summary','Per-beer forecast accuracy'),
    text('p','Compare baseline and candidate forecasts on complete non-overlapping calendar windows. The lowest historical error does not automatically replace the operational model.'),
    load,notice,content);
}

async function forecasts() {
  const data = await api('forecasts');
  const settings = form('Forecast demand settings', [field('Include external keg distribution in stock demand','include_keg_distribution','checkbox',data.settings?.include_keg_distribution ?? true)], 'Save forecast settings', f=>api('forecast/settings','PUT',{include_keg_distribution:f.include_keg_distribution.checked}));
  const warnings = [];
  if (data.receipt_history?.completeness === 'unverified') warnings.push(data.receipt_history.warning);
  if (data.stale_sales) warnings.push('Sales synchronization is stale or has not run.');
  if (data.unmapped_variants.length) warnings.push(data.unmapped_variants.length + ' unmapped POS variants.');
  if (data.invalid_receipt_count) warnings.push('Some receipt data could not be processed.');
  const cards = data.forecasts.map(f => el('article', {className:'forecast-card'},
    text('h3', f.name + ' · ' + (f.shared_keg_inventory ? 'Shared keg stock' : f.stock_type)),
    el('strong', {className:f.status === 'brew_now' ? 'urgent' : '', textContent:f.status.replaceAll('_',' ')}),
    el('dl', {}, ...[
      ['Inventory', formatVolume(f.stock_ml)], ['Daily demand', f.forecast ? formatVolume(f.forecast.daily_ml) : 'Insufficient history'],
      ['Days remaining', f.days_remaining], [f.supply_type==='purchased'?'Order by':'Brew by', f.brew_date], ['Stockout', f.stockout_date],
      ['Reorder level', f.reorder_ml == null ? null : formatVolume(f.reorder_ml)], ['Backtest MAE', f.forecast ? formatVolume(f.forecast.backtest_mae_ml) : null],
      ['Demand model', f.forecast?.method === 'annual_weekday' ? 'Annual and weekday pattern (calendar-day projection)' : f.forecast?.method === 'annual_seasonal' ? 'Annual seasonal pattern (calendar-month projection)' : f.forecast?.method === 'weekday' ? 'Weekday pattern (day-by-day stock projection)' : f.forecast?.method ?? null],
    ].flatMap(([k,v]) => [text('dt',k),text('dd',v)])),
    ...Object.entries(f.channel_forecasts ?? {}).map(([channel,detail])=>text('p',
      ({draft:'Taproom draft',distribution:'Distribution kegs',can:f.shared_keg_inventory?'On-demand cans':'Packaged cans'})[channel]+': '+(detail.forecast ? formatVolume(detail.forecast.daily_ml)+' / day' : detail.status.replaceAll('_',' ')))),
    text('p', f.provisional ? 'Provisional: incomplete or stale data.' : 'Historical stock availability may be incomplete.'),
    ...(f.with_scheduled_supply?.stockout_date ? [text('p','Conditional stockout with scheduled supply: '+f.with_scheduled_supply.stockout_date),text('p',(f.supply_type==='purchased'?'Conditional order date: ':'Conditional brew date: ')+f.with_scheduled_supply.brew_date)] : []),
    ...(f.scheduled_receipts??[]).map(r=>text('p','Planned receipt: '+r.ready_date+' · '+formatVolume(r.volume_ml))),
    ...(f.configured_safety_stock?[text('p','Configured safety stock (advisory): '+formatVolume(f.configured_safety_stock.safety_stock_ml)),text('p','Configured trigger: '+formatVolume(f.configured_safety_stock.reorder_point_ml))]:[]),depletionChart(f)));
  return [text('h2','Demand forecasts'), text('p','As of ' + data.as_of), settings, text('p','Excluding distribution changes projected demand only; recorded sales and physical stock deductions remain unchanged. Separate channel estimates remain visible.'), ...warnings.map(w => el('p',{className:'warning',textContent:w})),
    ...(cards.length?[breweryForecast(data.forecasts),demandAccuracy(data.forecasts)]:[]), cards.length ? el('div',{className:'cards'},...cards) : text('p','Add beers and import sales to begin forecasting.')];
}

function inventoryVisuals(stocks,events,beers,forecasts) {
  const max=Math.max(1,...stocks.map(s=>Math.abs(s.volume_ml??0)));
  const cards=stocks.map(s=>{
    const prediction=forecasts.find(f=>f.beer_id===s.beer_id&&f.stock_type===s.stock_type);
    const low=s.volume_ml!=null&&(s.volume_ml<=0||prediction?.status==='brew_now');
    const label=s.volume_ml==null?'Unknown stock':s.volume_ml<0?'Negative balance':low?'Low stock':'Counted balance';
    return el('article',{className:'forecast-card'},text('h4',s.name+' · '+s.stock_type),
      text('strong',formatVolume(s.volume_ml)),text('p',label),
      ...(s.volume_ml==null?[]:[el('meter',{min:-max,max,value:s.volume_ml,ariaLabel:s.name+' '+s.stock_type+' balance'}),
        text('p','Manual movement since count: '+formatVolume(s.manual_delta_ml)),text('p','POS consumption since count: '+formatVolume(s.pos_consumed_ml))]));
  });
  const beer=field('Movement beer','beer','select','all',[['all','All beers'],...beers.map(b=>[b.id,b.name])]);
  const type=field('Movement stock type','stock','select','all',[['all','All stock types'],...stockChoices]);
  const output=el('div',{});
  function draw() {
    const id=beer.querySelector('select').value, stock=type.querySelector('select').value;
    const rows=events.filter(e=>!e.deleted_at&&(id==='all'||String(e.beer_id)===id)&&(stock==='all'||e.stock_type===stock));
    const scale=Math.max(1,...rows.map(e=>Math.abs(e.volume_ml)));
    output.replaceChildren(...(rows.length?rows.map(e=>el('div',{className:'editor'},
      text('p',formatTimestamp(e.occurred_at)+' · '+(beers.find(b=>b.id===e.beer_id)?.name??'Unknown beer')+' · '+e.stock_type+' · '+e.kind),
      text('p',(e.original_quantity!=null&&e.original_unit?e.original_quantity+' '+e.original_unit+' · ':'')+formatVolume(e.volume_ml)+(e.kind==='count'?' · Physical baseline, not movement':'')),
      el('meter',{min:-scale,max:scale,value:e.volume_ml,ariaLabel:'Event '+e.id+' volume'}))):[text('p','No matching active inventory events.')]));
  }
  for(const c of [beer,type]) c.addEventListener('change',draw);
  draw();
  return el('section',{},text('h3','Stock balance visualization'),text('p','Current ledger balances; unknown counts are not zero. Low stock uses zero/negative balances or existing urgent forecasts.'),
    el('div',{className:'cards'},...cards),text('h3','Recorded stock movement timeline'),
    text('p','Latest 500 manual and production events; excludes deleted events and individual POS sales. Counts reset the baseline and are not additive.'),
    el('div',{className:'fields'},beer,type),output);
}

async function inventory() {
  const [data, beers, events, packaging, forecastData] = await Promise.all([api('inventory'),api('beers'),api('inventory/events'),api('history/packaging'),api('forecasts')]);
  const choices = beers.map(b => [b.id,b.name]);
  let pendingKey = null;
  let pendingPayload = null;
  const editor = form('Record inventory event', [
    field('Beer','beer_id','select',choices[0]?.[0],choices),
    field('Stock type','stock_type','select','draft',stockChoices),
    field('Event','kind','select','count',[['count','Physical count'],['packaged','Packaged'],['waste','Waste'],['adjustment','Adjustment'],['distribution','Distribution (not in POS)']]),
    field('Quantity','quantity','number','0'),
    field('Unit','unit','select','sixtel',[['sixtel','Sixtels'],['bbl','US beer barrels (bbl)'],['l','Liters'],['ml','Milliliters']]),
    field('Local date/time','occurred_at','datetime-local', new Date(Date.now()-new Date().getTimezoneOffset()*60000).toISOString().slice(0,16)),
    field('Reason / reference','note'),
  ],'Record event', f => {
    if (!f.beer_id.value) throw new Error('Add a beer first.');
    const amount = f.quantity.value;
    if (amount === '' || !Number.isFinite(Number(amount))) throw new Error('Enter a valid quantity.');
    const payload = {beer_id:Number(f.beer_id.value),stock_type:f.stock_type.value,
      kind:f.kind.value,quantity:amount,unit:f.unit.value,
      occurred_at:new Date(f.occurred_at.value).toISOString(),note:f.note.value};
    const signature = JSON.stringify(payload);
    if (signature !== pendingPayload) {
      pendingKey = Array.from(crypto.getRandomValues(new Uint32Array(4)), n => n.toString(16).padStart(8,'0')).join('');
      pendingPayload = signature;
    }
    return api('inventory/events','POST',{event_key:pendingKey,...payload});
  });
  const draftUnits = [['sixtel','Sixtels'],['bbl','US beer barrels (bbl)'],['l','Liters'],['ml','Milliliters']];
  const canUnits = [['can','Cans'],['l','Liters'],['ml','Milliliters']];
  const input = editor.elements.quantity;
  const unitInput = editor.elements.unit;
  const stockInput = editor.elements.stock_type;
  const estimate = text('p','Equivalent inventory volume: 0 mL');
  input.step = 'any';
  const updateUnits = () => {
    const choices = stockInput.value === 'can' ? canUnits : draftUnits;
    const previous = unitInput.value;
    unitInput.replaceChildren(...choices.map(([value,label]) => el('option',{value,textContent:label})));
    if (choices.some(([value]) => value === previous)) unitInput.value = previous;
    updateEstimate();
  };
  const canVolume = () => {
    const date = new Date(editor.elements.occurred_at.value);
    if (!Number.isFinite(date.getTime())) return null;
    const parts = new Intl.DateTimeFormat('en-US',{
      timeZone:'America/Costa_Rica',year:'numeric',month:'2-digit'
    }).formatToParts(date);
    const year = parts.find(p=>p.type==='year')?.value;
    const month = parts.find(p=>p.type==='month')?.value;
    const key = year+'-'+month+'-01';
    const setting = [...packaging].filter(p=>p.effective_month<=key)
      .sort((a,b)=>a.effective_month.localeCompare(b.effective_month)).at(-1);
    return setting?.can_ml ?? null;
  };
  function updateEstimate() {
    const value = Number(input.value);
    const factor = {sixtel:19558,bbl:117347.765,l:1000,ml:1,can:canVolume()}[unitInput.value];
    if (!Number.isFinite(value) || factor == null) {
      estimate.textContent = 'Enter a valid quantity and date for conversion.';
      return;
    }
    let converted = Math.round(Math.abs(value)*factor);
    if (['waste','distribution'].includes(editor.elements.kind.value) ||
        (editor.elements.kind.value==='adjustment' && value<0)) converted = -converted;
    estimate.textContent = 'Equivalent inventory volume: '+converted.toLocaleString()+' mL (stored internally)';
  }
  stockInput.addEventListener('change',updateUnits);
  for(const key of ['quantity','unit','kind','occurred_at'])
    editor.elements[key].addEventListener('input',updateEstimate);
  editor.append(estimate);
  updateUnits();

  const editSections = [];
  const describeImpact = preview => preview.impact.map(i =>
    i.name+' · '+i.stock_type+': '+formatVolume(i.before_ml)+' → '+formatVolume(i.after_ml)).join('\\n');
  const eventRows = events.map(e => {
    const managed = !e.revision || ['production:','reconciliation:'].some(prefix=>(e.event_key??'').startsWith(prefix));
    const deleted = Boolean(e.deleted_at);
    const controls = el('div',{className:'event-actions'});
    if (managed) {
      controls.append(text('span','Managed automatically'));
    } else {
      const mutate = (label,action) => {
        const button = el('button',{type:'button',textContent:label,
          ariaLabel:label+' inventory event #'+e.id});
        button.addEventListener('click',async () => {
          button.disabled = true;
          try {
            const endpoint = 'inventory/events/'+e.id;
            const body = {expected_revision:e.revision};
            const preview = await api(endpoint+'/preview','POST',{...body,action});
            if (!confirm(label+' inventory event #'+e.id+'?\\n'+describeImpact(preview)+
                '\\nPhysical counts reset inventory baselines; future balances are recalculated.')) return;
            await api(endpoint+(action==='restore'?'/restore':''),action==='delete'?'DELETE':'POST',body);
            status.textContent = 'Saved.';
            await render(current,true);
          } catch(error) {
            status.textContent = error.message;
          } finally {
            button.disabled = false;
          }
        });
        return button;
      };
      if (deleted) {
        controls.append(mutate('Restore','restore'));
      } else {
        const when = new Date(e.occurred_at);
        const local = new Date(when.getTime()-when.getTimezoneOffset()*60000).toISOString().slice(0,16);
        const editorFields = [
          field('Beer','beer_id','select',e.beer_id,choices),
          field('Stock type','stock_type','select',e.stock_type,stockChoices),
          field('Event','kind','select',e.kind,[['count','Physical count'],['packaged','Packaged'],['waste','Waste'],['adjustment','Adjustment'],['distribution','Distribution (not in POS)']]),
          field('Quantity','quantity','number',e.original_quantity ?? (e.kind==='adjustment'?e.volume_ml:Math.abs(e.volume_ml))),
          field('Unit','unit','select',e.original_unit ?? 'ml',e.stock_type==='can'?canUnits:draftUnits),
          field('Local date/time','occurred_at','datetime-local',local),
          field('Reason / reference','note','text',e.note)
        ];
        const edit = form('Edit inventory event #'+e.id,editorFields,'Save changes',async f=>{
          const amount = f.quantity.value;
          const updated = {event_key:e.event_key,beer_id:Number(f.beer_id.value),
            stock_type:f.stock_type.value,kind:f.kind.value,quantity:amount,unit:f.unit.value,
            occurred_at:new Date(f.occurred_at.value).toISOString(),note:f.note.value};
          const body = {expected_revision:e.revision,event:updated};
          const preview = await api('inventory/events/'+e.id+'/preview','POST',{...body,action:'edit'});
          if (!confirm('Save changes to inventory event #'+e.id+'?\\n'+describeImpact(preview)+
              '\\nCounts and POS deductions will be recalculated chronologically.')) {
            throw new Error('Edit cancelled.');
          }
          return api('inventory/events/'+e.id,'PUT',body);
        });
        edit.elements.quantity.step = 'any';
        const refreshUnits = () => {
          const options = edit.elements.stock_type.value==='can'?canUnits:draftUnits;
          const previous = edit.elements.unit.value;
          edit.elements.unit.replaceChildren(...options.map(([value,label])=>el('option',{value,textContent:label})));
          if(options.some(([value])=>value===previous)) edit.elements.unit.value=previous;
        };
        edit.elements.stock_type.addEventListener('change',refreshUnits);
        const section = el('details',{className:'editor'},text('summary','Edit event #'+e.id),edit);
        editSections.push(section);
        const open = el('button',{type:'button',textContent:'Edit',ariaLabel:'Edit inventory event #'+e.id});
        open.addEventListener('click',()=>{section.open=true;section.scrollIntoView({block:'nearest'});});
        controls.append(open,mutate('Delete','delete'));
      }
    }
    return [formatTimestamp(e.occurred_at),beers.find(b=>b.id===e.beer_id)?.name,e.stock_type,
      e.kind+(deleted?' (deleted)':''),e.original_unit && e.original_quantity != null ? el('div',{},text('strong',e.original_quantity+' '+e.original_unit),text('p',formatVolume(e.volume_ml))) : el('div',{},text('span',formatVolume(e.volume_ml)),text('p','Legacy / original unit unknown')),e.note,controls];
  });
  const physical=data.stocks.filter(s=>s.physical_pool!==false);
  const forecasts=forecastData.forecasts??[];
  const pools=physical.map(stock=>{
    const forecast=forecasts.find(f=>f.beer_id===stock.beer_id&&f.stock_type===stock.stock_type);
    const beer=beers.find(b=>b.id===stock.beer_id);
    return {...forecast,name:stock.name,beer_id:stock.beer_id,stock_type:stock.stock_type,stock_ml:stock.volume_ml,
      keg_ml:stock.keg_ml??forecast?.keg_ml??beer?.keg_ml,can_ml:stock.can_ml??forecast?.can_ml??beer?.can_ml,
      supply_type:forecast?.supply_type??beer?.supply_type};
  });
  const recordCount=pool=>{
    editor.elements.beer_id.value=String(pool.beer_id);
    stockInput.value=pool.stock_type;
    editor.elements.kind.value='count';
    input.value='';
    editor.elements.note.value='';
    updateUnits();
    editor.scrollIntoView({block:'nearest'});
    input.focus();
  };
  return [text('h2','Inventory'),beerCommandCards(pools,choices.length?recordCount:null),
    ...(choices.length?[editor]:[text('p','Add beers before recording stock.')]),
    inventoryVisuals(physical,events,beers,forecasts),text('p','Counts are physical baselines. Enter distribution only if it is not recorded in the POS.'),
    detailTable('Detailed stock balances',['Beer','Stock','Volume','Sixtel equivalents','Counted at'],data.stocks.filter(s=>s.physical_pool!==false).map(s=>[s.name,s.stock_type,formatVolume(s.volume_ml),s.stock_type==='draft'&&s.volume_ml!=null?(s.volume_ml/s.keg_ml).toFixed(2):null,formatTimestamp(s.counted_at)])),
    data.unmapped_variants.length ? el('section',{className:'warning'},
      text('p','Unmapped products (POS names; IDs shown only when catalog names are unavailable):'),
      el('ul',{},...(data.unmapped_products ?? data.unmapped_variants.map(variant_id=>({variant_id,display_name:variant_id})))
        .map(item=>el('li',{},text('span',item.display_name+' '),
          el('button',{type:'button',textContent:'Map product',
            ariaLabel:'Map '+item.display_name,onclick:()=>render('POS mappings')}))))) :
      text('p','No unmapped receipts reported.'),
    text('h3','Recent inventory events'),table(['Date','Beer','Stock','Event','Volume','Note','Actions'],eventRows),...editSections];
}

async function beers() {
  const items = await api('beers');
  return [text('h2','Beer configuration'), beerEditor({}), ...items.map(b=> {
    const details = el('details',{className:'editor'},text('summary',b.name + (b.active ? '' : ' (inactive)')),beerEditor(b));
    return details;
  })];
}

function servingHistoryEditor(variantId, baseline) {
  const base='pos/mappings/'+encodeURIComponent(variantId);
  const content=el('div',{});
  const feedback=el('p',{role:'status'});
  const loadButton=el('button',{type:'button',textContent:'Load / refresh serving history'});
  async function load() {
    loadButton.disabled=true;
    feedback.textContent='Loading serving history…';
    try {
      const [entries,audit]=await Promise.all([api(base+'/serving-history'),api(base+'/serving-audit')]);
      const confirmField=()=>field('Confirm historical volume recalculation','confirm','checkbox',false);
      const reasonField=()=>field('Reason (at least 10 characters)','reason');
      const confirmed=f=>{
        if(!f.confirm.checked) throw new Error('Confirm historical volume recalculation first.');
        if(f.reason.value.trim().length<10) throw new Error('Enter a reason of at least 10 characters.');
        return {reason:f.reason.value.trim(),confirm_historical_recalculation:true};
      };
      const replacement=f=>{
        const volume=Number(f.serving_ml.value);
        if(!Number.isSafeInteger(volume)||volume<1||volume>10000000) throw new Error('Enter a positive whole serving volume in mL (maximum 10000000).');
        return {effective_date:f.effective_date.value,serving_ml:volume};
      };
      const dateField=value=>field('Effective local date','effective_date','date',value);
      const volumeField=value=>field('Dated serving volume (mL)','serving_ml','number',value);
      const options={feedback,afterSave:async()=>{if(!await load())throw new Error('Change saved, but refreshing history failed. Reload before editing again.');}};
      const add=form('Add dated serving change',[dateField(''),volumeField(baseline),reasonField(),confirmField()],
        'Add serving change',f=>api(base+'/serving-history','POST',{...confirmed(f),...replacement(f)}),options);
      const editors=entries.map(entry=>{
        const correctionPath=base+'/serving-history/'+entry.effective_date+'/correct';
        const payload=f=>({...confirmed(f),expected_recorded_at:entry.recorded_at});
        return el('details',{className:'editor'},text('summary',entry.effective_date+' · '+entry.serving_ml+' mL'),
          text('p',entry.reason),
          form('Correct dated change',[dateField(entry.effective_date),volumeField(entry.serving_ml),reasonField(),confirmField()],
            'Save dated correction',f=>api(correctionPath,'POST',{...payload(f),replacement:replacement(f)}),options),
          form('Reverse dated change',[reasonField(),confirmField()],'Reverse serving change',
            f=>api(correctionPath,'POST',{...payload(f),replacement:null}),options));
      });
      const describe=entry=>entry?entry.effective_date+' · '+entry.serving_ml+' mL':'Removed';
      content.replaceChildren(add,text('h3','Effective serving changes'),...editors,
        ...(!entries.length?[text('p','No dated changes. The base mapping applies to all receipts.')]:[]),
        detailTable('Correction and reversal audit',['Recorded','Previous','Replacement','Reason'],
          audit.map(row=>[formatTimestamp(row.changed_at),describe(row.old_entry),describe(row.new_entry),row.reason])));
      feedback.textContent='Serving history loaded.';
      return true;
    } catch(error) {
      content.replaceChildren();
      feedback.textContent=error.message;
      return false;
    } finally {
      loadButton.disabled=false;
    }
  }
  loadButton.addEventListener('click',load);
  return el('details',{className:'editor'},text('summary','Dated serving history'),
    text('p','Before the first dated change, the base mapping applies. Each change applies from midnight in Costa Rica. Add a confirmed date rather than guessing. Corrections and reversals recalculate historical receipt volumes; reconcile physical inventory afterward.'),
    loadButton,feedback,content);
}

async function mappings() {
  const [items, beers] = await Promise.all([api('pos/variants'),api('beers')]);
  const choices = [['','Select beer'],...beers.map(b=>[b.id,b.name])];
  return [text('h2','Loyverse product mappings'),text('p','Map beer variants to a beer and serving size. Use Not a beer to exclude food, cocktails and other non-beer products. Existing mappings require controlled reconciliation to change.'),
    ...items.map(v=>{
      const label = [v.item_name,v.variant.sku,v.variant.option1_value,v.variant.option2_value,v.variant.option3_value].filter(Boolean).join(' · ');
      if (v.mapping) {
        const old = {beer_id:v.mapping.beer_id,serving_ml:v.mapping.serving_ml,channel:v.mapping.channel};
        const correction = form('Correct historical mapping',[
          field('Beer','beer_id','select',old.beer_id??'',choices),
          field('Channel','channel','select',old.channel,[...stockChoices,['distribution','Distribution'],['ignored','Not a beer / exclude from forecasts']]),
          field('Serving volume (mL)','serving_ml','number',old.serving_ml),
          field('Reason (at least 10 characters)','reason'),
          field('Recalculate historical sales and inventory','confirm','checkbox',false),
        ],'Apply correction',f=>{
          if (!f.confirm.checked) throw new Error('Confirm historical recalculation first.');
          const replacement = f.channel.value==='ignored'?{channel:'ignored'}:{beer_id:Number(f.beer_id.value),channel:f.channel.value,serving_ml:Number(f.serving_ml.value)};
          return api('pos/mappings/'+encodeURIComponent(v.variant_id)+'/correct','POST',{expected:old,replacement,reason:f.reason.value,confirm_historical_recalculation:true});
        });
        return el('details',{className:'editor'},text('summary',label || v.variant_id),text('p',old.channel==='ignored'?'Not a beer · Excluded from forecasts':old.channel+' · '+old.serving_ml+' mL · '+(beers.find(b=>b.id===old.beer_id)?.name ?? 'Unknown beer')),text('p','Warning: changes apply retroactively. Reconcile physical inventory after correction.'),correction,...(old.channel==='ignored'?[]:[servingHistoryEditor(v.variant_id,old.serving_ml)]));
      }
      const exclude = form('Exclude non-beer item', [], 'Not a beer', () => api('pos/mappings/'+encodeURIComponent(v.variant_id),'PUT',{channel:'ignored'}));
      return el('section', {className:'mapping-item'}, form(label || v.variant_id,[field('Beer','beer_id','select','',choices),field('Channel','channel','select','draft',[...stockChoices,['distribution','Distribution'],['ignored','Not a beer / exclude from forecasts']]),field('Serving volume (mL)','serving_ml','number',473)],'Save mapping',f=>api('pos/mappings/'+encodeURIComponent(v.variant_id),'PUT',f.channel.value==='ignored'?{channel:'ignored'}:{beer_id:Number(f.beer_id.value),channel:f.channel.value,serving_ml:Number(f.serving_ml.value)})), exclude);
    }),...(items.length ? [] : [text('p','No POS variants imported yet.')])];
}

function productionVessels(equipment,batches,beers) {
  const today=new Intl.DateTimeFormat('en-CA',{timeZone:'America/Costa_Rica',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
  const active=batches.filter(b=>!['completed','cancelled'].includes(b.status));
  const cards=equipment.filter(e=>['fermenter','brite'].includes(e.kind)).map(e=>{
    const reservations=active.filter(b=>b[e.kind+'_id']===e.id).map(b=>({
      batch:b,from:e.kind==='fermenter'?b.brew_date:b.transfer_date,to:e.kind==='fermenter'?b.transfer_date:b.ready_date
    })).sort((a,b)=>a.from.localeCompare(b.from));
    const current=reservations.filter(r=>r.from<=today&&r.to>=today);
    const reported=reservations.filter(r=>r.batch.status===(e.kind==='fermenter'?'fermenting':'conditioning'));
    const future=reservations.filter(r=>r.from>today);
    const conflict=reservations.some((r,i)=>reservations.slice(i+1).some(o=>r.from<=o.to&&o.from<=r.to));
    const state=!e.active?'Inactive':conflict?'Reservation conflict':current.length?'Reserved today':'No reservation today';
    return el('article',{className:'command-panel vessel-card'+(conflict?' vessel-conflict':'')},
      el('div',{className:'vessel-heading'},el('span',{className:'vessel-symbol',ariaHidden:'true'},text('span',e.kind==='fermenter'?'FV':'BT')),
        el('div',{},text('h4',e.name),text('p',e.kind+' · '+formatVolume(e.capacity_ml)),text('strong',state))),
      text('p','Reported stage: '+(reported.length?reported.map(r=>(beers.find(b=>b.id===r.batch.beer_id)?.name??'Unknown beer')+' · '+r.batch.status).join(', '):'None recorded')),
      text('p','Next reservation: '+(future.length?future[0].from+' · '+(beers.find(b=>b.id===future[0].batch.beer_id)?.name??'Unknown beer'):'None scheduled')),
      ...current.map(r=>text('p','Reserved: '+(beers.find(b=>b.id===r.batch.beer_id)?.name??'Unknown beer')+' through '+r.to)));
  });
  const stages=['planned','brewing','fermenting','conditioning'];
  return el('section',{className:'command-section'},text('h3','Vessel status'),text('p','Reservations are planned dates. Reported batch stages do not verify actual vessel occupancy or fill level.'),
    el('div',{className:'command-kpis'},...stages.map(stage=>el('article',{className:'command-kpi'},text('h3',stage),text('strong',String(active.filter(b=>b.status===stage).length))))),
    ...(cards.length?[el('div',{className:'command-beers'},...cards)]:[text('p','No fermenters or brite tanks configured.')]));
}

function productionTimeline(equipment,batches,beers,openBatch) {
  const dayMs=86400000;
  const today=new Intl.DateTimeFormat('en-CA',{timeZone:'America/Costa_Rica',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
  const start=field('Schedule start','start','date',today);
  const duration=field('Schedule days','duration','select','30',[['14','14 days'],['30','30 days'],['60','60 days'],['90','90 days']]);
  const output=el('div',{});
  const reservations=batches.flatMap(b=>[
    ['brewhouse',b.brewhouse_id,b.brew_date,b.brew_date],
    ['fermenter',b.fermenter_id,b.brew_date,b.transfer_date],
    ['brite',b.brite_id,b.transfer_date,b.ready_date]
  ].map(([kind,id,from,to])=>({b,kind,id,from,to})));
  const active=r=>!['completed','cancelled'].includes(r.b.status);
  const overlaps=r=>active(r)&&reservations.some(o=>o!==r&&active(o)&&o.id===r.id&&o.from<=r.to&&r.from<=o.to);
  function draw() {
    const origin=Date.parse(start.querySelector('input').value+'T00:00:00Z');
    const days=Number(duration.querySelector('select').value);
    if(!Number.isFinite(origin)) {
      output.replaceChildren(text('p','Choose a valid start date.'));
      return;
    }
    const last=origin+(days-1)*dayMs;
    const visible=reservations.filter(r=>Date.parse(r.from)<=last&&Date.parse(r.to)>=origin);
    const grid=el('div',{className:'editor'});
    const axis=el('div',{className:'schedule-axis',ariaLabel:'Calendar dates'});
    for(let day=0;day<days;day+=7) {
      const date=new Date(origin+day*dayMs).toISOString().slice(0,10);
      const tick=text('span',date.slice(5));
      tick.style.left=(100*day/days)+'%';
      axis.append(tick);
    }
    grid.append(axis);
    for(const vessel of equipment) {
      const records=visible.filter(r=>r.id===vessel.id);
      grid.append(text('h4',vessel.name+' · '+vessel.kind+(vessel.active?'':' · inactive')));
      if(!records.length) grid.append(text('p','No scheduled reservations in this period.'));
      for(const r of records) {
        const a=Math.max(0,(Date.parse(r.from)-origin)/dayMs);
        const z=Math.min(days-1,(Date.parse(r.to)-origin)/dayMs);
        const label='Batch '+r.b.id+' · '+(beers.find(b=>b.id===r.b.beer_id)?.name??'Unknown beer')+' · '+r.b.status+(overlaps(r)?' · overlapping reservation':'');
        const track=el('div',{className:'schedule-track'});
        const bar=el('div',{className:'schedule-bar'+(active(r)?'':' schedule-inactive')+(overlaps(r)?' schedule-conflict':''),title:label});
        bar.style.marginInlineStart=(100*a/days)+'%';
        bar.style.width=(100*(z-a+1)/days)+'%';
        track.append(bar);
        grid.append(text('p',label+' · '+r.from+' to '+r.to),track,
          el('button',{type:'button',className:'command-action',onclick:()=>openBatch(r.b.id)},text('span','View batch '+r.b.id)));
      }
    }
    output.replaceChildren(text('p','Schedule window: '+new Date(origin).toISOString().slice(0,10)+' to '+new Date(last).toISOString().slice(0,10)),
      grid,detailTable('Detailed equipment reservations',['Equipment','Batch','Scheduled from','Scheduled through','Status','Reservation overlap'],visible.map(r=>[
        equipment.find(e=>e.id===r.id)?.name??r.kind,r.b.id,r.from,r.to,r.b.status,overlaps(r)?'Yes':'No'
      ])));
  }
  for(const control of [start,duration]) control.addEventListener('change',draw);
  draw();
  return el('section',{},text('h3','Equipment occupancy schedule'),text('p','Inclusive planned reservation dates, not actual vessel occupancy. Actual stage timestamps are not recorded; completed and cancelled batches are historical plans only.'),
    el('div',{className:'fields'},start,duration),output);
}

async function production() {
  const [equipment, batches, beers] = await Promise.all([api('production/equipment'),api('production/batches'),api('beers')]);
  const choices = beers.filter(b=>b.active).map(b=>[b.id,b.name]);
  const vessels = kind => equipment.filter(e=>e.kind===kind&&e.active).map(e=>[e.id,e.name]);
  const dateAt = days => {
    const d = new Date();
    d.setDate(d.getDate()+days);
    return new Intl.DateTimeFormat('en-CA',{timeZone:'America/Costa_Rica',year:'numeric',month:'2-digit',day:'2-digit'}).format(d);
  };
  const makeKey = () => Array.from(crypto.getRandomValues(new Uint32Array(4)),n=>n.toString(16).padStart(8,'0')).join('');
  const batchForm = b => {
    let key = b.batch_key || makeKey();
    return form(b.id?'Reschedule batch '+b.id:'Schedule a batch',[
      field('Beer','beer_id','select',b.beer_id??choices[0]?.[0],choices),
      field('Brew date','brew_date','date',b.brew_date??dateAt(1)),
      field('Transfer date','transfer_date','date',b.transfer_date??dateAt(16)),
      field('Ready date','ready_date','date',b.ready_date??dateAt(22)),
      ...['brewhouse','fermenter','brite'].map(kind=>field(kind[0].toUpperCase()+kind.slice(1),kind+'_id','select',b[kind+'_id']??vessels(kind)[0]?.[0],vessels(kind))),
      field('Expected draft (mL)','draft_ml','number',b.draft_ml??700000),
      field('Expected cans (mL)','can_ml','number',b.can_ml??0),
    ],'Save batch', f=>api('production/batches'+(b.id?'/'+b.id:''),b.id?'PUT':'POST',{
      batch_key:key,beer_id:Number(f.beer_id.value),brew_date:f.brew_date.value,transfer_date:f.transfer_date.value,ready_date:f.ready_date.value,
      brewhouse_id:Number(f.brewhouse_id.value),fermenter_id:Number(f.fermenter_id.value),brite_id:Number(f.brite_id.value),
      draft_ml:Number(f.draft_ml.value),can_ml:Number(f.can_ml.value),
    }));
  };
  const next = {planned:'brewing',brewing:'fermenting',fermenting:'conditioning'};
  const nodes = batches.map(b=>{
    const active = !['completed','cancelled'].includes(b.status);
    const actions = [];
    if (b.status==='planned') actions.push(batchForm(b));
    if (next[b.status]) actions.push(form('Advance production',[],'Mark '+next[b.status],()=>api('production/batches/'+b.id+'/status','POST',{status:next[b.status]})));
    if (b.status==='conditioning') actions.push(form('Record actual packaged yield',[field('Draft (mL)','draft_ml','number',b.draft_ml),field('Cans (mL)','can_ml','number',b.can_ml)],'Complete and add inventory',f=>api('production/batches/'+b.id+'/complete','POST',{draft_ml:Number(f.draft_ml.value),can_ml:Number(f.can_ml.value)})));
    if(active) actions.push(form('Cancel batch',[],'Cancel batch',()=>{if(!confirm('Cancel this production batch?')) throw new Error('Cancellation aborted.'); return api('production/batches/'+b.id+'/status','POST',{status:'cancelled'});}));
    const stages=['planned','brewing','fermenting','conditioning','completed'];
    const stageIndex=stages.indexOf(b.status);
    const vesselName=kind=>equipment.find(e=>e.id===b[kind+'_id'])?.name??'Not assigned';
    const name=beers.find(x=>x.id===b.beer_id)?.name??'Unknown beer';
    const editor=el('details',{className:'editor batch-actions'},text('summary','Batch '+b.id+' · '+name+' · '+b.status+' · '+b.ready_date),
      ...(actions.length?actions:[text('p','This batch is closed; no production actions available.')]));
    const progress=el('ol',{className:'batch-stages',ariaLabel:'Reported production stage'},
      ...stages.map((stage,index)=>{
        const item=el('li',{className:b.status==='cancelled'?'':index===stageIndex?'batch-current':index<stageIndex?'batch-past':''},stage);
        if(index===stageIndex)item.setAttribute('aria-current','step');
        return item;
      }));
    return el('article',{className:'command-panel batch-card'},
      el('div',{className:'batch-heading'},text('h4',name+' · Batch '+b.id),text('strong',b.status)),
      ...(b.status==='cancelled'?[text('p','Cancelled batch')]:[progress]),
      text('p','Planned brew: '+b.brew_date+' · Transfer: '+b.transfer_date),
      text('p','Planned ready: '+b.ready_date),
      text('p','Fermenter: '+vesselName('fermenter')+' · Brite: '+vesselName('brite')),
      text('p','Recorded batch yield: Draft '+formatVolume(b.draft_ml)+' · Cans '+formatVolume(b.can_ml)),
      editor);
  });
  return [text('h2','Production scheduling'),productionVessels(equipment,batches,beers),productionTimeline(equipment,batches,beers,id=>{
      const editor=nodes[batches.findIndex(b=>b.id===id)].querySelector('.batch-actions');
      editor.open=true;
      editor.querySelector('summary').focus();
    }),text('p','Planned batches reserve equipment by date. Only completed packaging increases physical stock. Record opening stock counts before packaging.'),
    detailTable('Detailed batch schedule',['Batch','Beer','Brew','Transfer','Ready','Fermenter','Brite','Status'],batches.map(b=>[b.id,beers.find(x=>x.id===b.beer_id)?.name,b.brew_date,b.transfer_date,b.ready_date,equipment.find(e=>e.id===b.fermenter_id)?.name,equipment.find(e=>e.id===b.brite_id)?.name,b.status])),
    ...(choices.length?[batchForm({})]:[text('p','Add an active beer first.')]),text('h3','Batch management'),
    ...(nodes.length?[el('div',{className:'batch-grid'},...nodes)]:[text('p','No production batches scheduled.')]),text('h3','Equipment configuration'),
    ...equipment.map(e=>el('details',{className:'editor'},text('summary',e.name+' · '+formatVolume(e.capacity_ml)),form('Equipment settings',[field('Capacity (mL)','capacity_ml','number',e.capacity_ml),field('Active','active','checkbox',e.active)],'Save equipment',f=>api('production/equipment/'+e.id,'PUT',{capacity_ml:Number(f.capacity_ml.value),active:f.active.checked}))))];
}

async function historicalImport() {
  const fields = [
    field('Draft pint (mL)','pint_ml','number',473),
    field('Distribution keg (mL)','keg_ml','number',19558),
    field('Historical can (mL)','old_can_ml','number',473),
    field('Current can (mL)','new_can_ml','number',355),
    field('Can transition month','can_change_month','date','2026-08-01'),
  ];
  const file = el('input',{type:'file',accept:'.csv,.tsv,text/csv,text/tab-separated-values'});
  file.setAttribute('aria-label','Historical sales file');
  const source = el('textarea',{required:true,rows:8});
  source.setAttribute('aria-label','Historical CSV or TSV');
  const preview = el('button',{type:'submit',className:'primary',textContent:'Preview import'});
  const commit = el('button',{type:'button',disabled:true,textContent:'Confirm import'});
  const result = el('div');
  const message = el('p',{role:'status'});
  let payload = null, revision = 0;
  const invalidate = () => {
    revision++;
    payload = null;
    commit.disabled = true;
    result.replaceChildren();
    message.textContent = '';
  };
  const editor = el('form',{className:'editor'},el('div',{className:'fields'},...fields),
    el('label',{},text('span','Choose CSV or TSV file'),file),
    el('label',{},text('span','Or paste historical sales'),source),preview,commit,message,result);
  editor.addEventListener('input',invalidate);
  file.addEventListener('change',async () => {
    invalidate();
    const token = revision;
    const selected = file.files[0];
    if (!selected) return;
    try {
      if (selected.size > 1000000) throw new Error('File is too large.');
      const value = await selected.text();
      if (token === revision) source.value = value;
    } catch (error) {
      if (token === revision) message.textContent = error.message;
    }
  });
  editor.addEventListener('submit',async event => {
    event.preventDefault();
    invalidate();
    const token = revision;
    preview.disabled = true;
    try {
      const f = editor.elements;
      const data = await api('history/monthly/preview','POST',{text:source.value,
        pint_ml:Number(f.pint_ml.value),keg_ml:Number(f.keg_ml.value),
        old_can_ml:Number(f.old_can_ml.value),new_can_ml:Number(f.new_can_ml.value),
        can_change_month:f.can_change_month.value});
      if (token !== revision) return;
      result.replaceChildren(table(['Month','Draft','Distribution kegs','Distribution cans','Can size (mL)','Total','Status'],
        data.rows.map(r=>[r.month,formatVolume(r.taproom_ml),formatVolume(r.distribution_keg_ml),formatVolume(r.distribution_can_ml),r.can_ml,formatVolume(r.total_ml),r.status])));
      payload = data.importable ? data.import_payload : null;
      commit.disabled = !payload;
      message.textContent = payload ? 'Review the preview before confirming.' : 'Conflicting months must be resolved before importing.';
    } catch (error) {
      if (token === revision) message.textContent = error.message;
    } finally {
      preview.disabled = false;
    }
  });
  commit.addEventListener('click',async () => {
    if (!payload) return;
    const token = revision;
    const approved = payload;
    commit.disabled = true;
    preview.disabled = true;
    try {
      const data = await api('history/monthly/import','POST',approved);
      if (token === revision) {
        invalidate();
        message.textContent = 'Imported '+data.inserted+' months; '+data.unchanged+' unchanged.';
      }
    } catch (error) {
      if (token === revision) {
        message.textContent = error.message;
        commit.disabled = false;
      }
    } finally {
      preview.disabled = false;
    }
  });
  return [text('h2','Historical sales import'),text('p','Preview monthly aggregate sales before importing. Financial columns are ignored. Imports do not change physical inventory.'),editor];
}

function historyVerification(rows=[]) {
  const month = field('POS month to review','month','month');
  const pending=rows.filter(r=>r.source==='pos'&&['unverified','reconciled'].includes(r.status));
  const latest=pending.at(-1)?.month.slice(0,7);
  const monthInput=month.querySelector('input');
  if(latest) monthInput.value=latest;
  const nowParts=new Intl.DateTimeFormat('en-CA',{timeZone:'America/Costa_Rica',year:'numeric',month:'2-digit'}).formatToParts(new Date());
  const currentMonth=nowParts.find(p=>p.type==='year').value+'-'+nowParts.find(p=>p.type==='month').value;
  const [year,monthNumber]=currentMonth.split('-').map(Number);
  monthInput.max=new Date(Date.UTC(year,monthNumber-2,1)).toISOString().slice(0,7);
  const review = el('div',{className:'editor'});
  const feedback=el('p',{role:'status',className:'notice',ariaLabel:'POS verification result'});
  const button = el('button',{type:'button',textContent:'Review POS month',onclick:()=>loadReview()});
  async function loadReview(preserveFeedback=false){
    if(!preserveFeedback)feedback.textContent='';
    review.replaceChildren();
    const selected = month.querySelector('input').value;
    if (!selected) { review.append(text('p','Choose a completed month.')); return; }
    button.disabled = true;
    review.append(text('p','Checking POS month…'));
    try {
      const path = 'history/monthly/verification/'+selected+'-01';
      const row = await api(path);
      review.replaceChildren();
      review.append(text('p',selected+' · '+row.status+' · '+formatVolume(row.total_ml)),
        text('p','Draft: '+formatVolume(row.taproom_ml)+' · Kegs: '+formatVolume(row.distribution_keg_ml)+' · Cans: '+formatVolume(row.distribution_can_ml)),
        text('p','Observed dates: '+(row.first_receipt_day||'None')+' to '+(row.last_receipt_day||'None')),
        text('p','Unmapped lines: '+row.unmapped_lines+' · Invalid lines: '+row.invalid_lines));
      if(row.reconciliation_blockers?.includes('initial_month_coverage_unknown')) review.append(text('p','Automatic reconciliation is unavailable because initial POS history starts after the first day of this month. Compare the full month with an independent report or import complete historical totals.'));
      if(row.status==='reconciled') review.append(text('p','Automatically reconciled. Included in historical forecasting when eligible. Independent verification is optional.'));
      if (row.status==='complete') {
        review.append(text('p',row.confirmed_zero?'Confirmed zero net sales.':'Verified complete month.'),
          text('p',row.verification_note),
          form('Revoke POS verification',[field('Confirm revocation','confirm','checkbox',false)],'Revoke verification',f=>{
            if (!f.confirm.checked) throw new Error('Confirm revocation first.');
            return api(path,'DELETE',{});
          },{feedback,afterSave:()=>loadReview(true)}));
      } else if (row.can_verify) {
        const reportFields = [
          field('External report evidence (at least 10 characters)','note','text'),
          field('External net draft pints','taproom_pints','number',''),
          field('External net distribution kegs','distribution_kegs','number',''),
          field('External net cans','distribution_cans','number',''),
          field('I checked all stores and mapped beer channels in Costa Rica time, net of refunds excluding cancelled receipts','confirmed','checkbox',false)
        ];
        for (const label of reportFields.slice(1,4)) label.querySelector('input').step='any';
        const comparison = el('div',{role:'status',ariaLabel:'External report comparison'});
        const report = f => {
          if (f.note.value.trim().length<10) throw new Error('Provide at least 10 characters of evidence.');
          if (['taproom_pints','distribution_kegs','distribution_cans'].some(k=>f[k].value===''))
            throw new Error('Enter all three independent report totals, including explicit zeros.');
          return {month:selected+'-01',timezone:'America/Costa_Rica',
            scope:'all_stores_all_mapped_beer_channels',basis:'net_sales_excluding_cancelled',
            reference:f.note.value.trim(),taproom_pints:f.taproom_pints.value,
            distribution_kegs:f.distribution_kegs.value,distribution_cans:f.distribution_cans.value};
        };
        const approval = form('Approve POS month',reportFields,'Verify month',async f=>{
          if (!f.confirmed.checked) throw new Error('Confirm external report comparison first.');
          const external_report=report(f);
          const result=await api(path+'/compare','POST',external_report);
          if (!result.can_verify) throw new Error('Report differs from observed totals or receipt diagnostics remain.');
          return api(path,'PUT',{fingerprint:row.fingerprint,note:f.note.value.trim(),
            confirmed_complete:true,external_report});
        },{feedback,afterSave:()=>loadReview(true)});
        const compare=el('button',{type:'button',textContent:'Compare external report',onclick:async()=>{
          compare.disabled=true;
          try {
            const result=await api(path+'/compare','POST',report(approval.elements));
            comparison.replaceChildren(table(['Channel','Imported net units','External net units','Difference'],
              result.channels.map(c=>[c.channel,c.observed,c.reported,c.difference])),
              text('p',result.can_verify?'Totals match; manual approval still required.':'Discrepancy or receipt diagnostics prevent approval.'));
          } catch(error) {comparison.replaceChildren(text('p',error.message));}
          finally {compare.disabled=false;}
        }});
        approval.insertBefore(compare,approval.lastChild);
        approval.addEventListener('input',()=>comparison.replaceChildren());
        review.append(approval,comparison);
      } else {
        review.append(text('p','Cannot verify: complete the sync and resolve receipt diagnostics.'),text('p','Independent verification is blocked until the issues below are resolved. No approval has been recorded.'));
        const reasons={month_in_progress:'Month is still in progress',sync_before_month_end:'POS sync has not reached month end',invalid_receipts:'Invalid receipts require attention',unmapped_lines:'Map or ignore the unmapped products',invalid_lines:'Invalid receipt quantities require attention'};
        for(const reason of row.verification_blockers??[]) review.append(text('p',reasons[reason]??reason));
        if(row.unmapped_lines) {
          const resolver=el('section',{className:'editor'},text('h4','Resolve unmapped products'),
            text('p','Mappings apply to all historical receipts for the selected variant and may affect calculated stock. Only exclude products that are not beer.'));
          review.append(resolver);
          const products=row.unmapped_products??[];
          if(products.length){
            try {
              const [variants,beers]=await Promise.all([api('pos/variants'),api('beers')]);
              const choices=[['','Select beer'],...beers.map(b=>[b.id,b.name])];
              for(const item of products){
                const v=variants.find(v=>v.variant_id===item.variant_id);
                const label=[v?.item_name??item.item_name,v?.variant?.sku??item.sku,v?.variant?.option1_value,v?.variant?.option2_value,v?.variant?.option3_value].filter(Boolean).join(' · ')||item.variant_name||item.variant_id||'Missing variant ID';
                const entry=el('article',{className:'editor'},text('h5',label),
                  text('p',item.line_count+' receipt lines · '+item.first_day+' to '+item.last_day));
                resolver.append(entry);
                if(!v||v.mapping){
                  entry.append(text('p',v?.mapping?'Mapping already exists; review this month again.':'Variant is absent from the POS catalog. Sync the catalog or review the original receipt.'));
                  continue;
                }
                const save=payload=>api('pos/mappings/'+encodeURIComponent(v.variant_id),'PUT',payload);
                const options={feedback,afterSave:()=>loadReview(true)};
                entry.append(form('Map '+label,[field('Beer','beer_id','select','',choices),
                  field('Channel','channel','select','draft',[['draft','Draft'],['can','Cans'],['distribution','Distribution kegs']]),
                  field('Serving volume (mL)','serving_ml','number','')],'Save mapping',f=>save({beer_id:Number(f.beer_id.value),channel:f.channel.value,serving_ml:Number(f.serving_ml.value)}),options),
                  form('Exclude '+label,[field('Confirm this is not beer','confirm','checkbox',false)],'Not a beer',f=>{
                    if(!f.confirm.checked)throw new Error('Confirm this product is not beer before excluding it.');
                    return save({channel:'ignored'});
                  },options));
              }
            } catch(error){resolver.append(text('p','Unable to load mapping controls: '+error.message));}
          }else resolver.append(text('p','No product details returned. Refresh POS history or open the mapping list.'));
          resolver.append(el('button',{type:'button',textContent:'Open POS mappings',onclick:()=>render('POS mappings')}));
        }
      }
    } catch (error) { review.replaceChildren(text('p',error.message));if(preserveFeedback)throw error; }
    finally { button.disabled=false; }
  }
  const section=el('section',{className:'editor pos-verification',id:'pos-verification'},text('h3','Verify historical POS coverage'),
    text('p','Eligible completed POS months are reconciled automatically and can contribute to forecasting. Independent report verification is optional. All observed sales remain visible.'),
    text('p','Open Loyverse Back Office and obtain independent net unit totals for the completed month, across all stores and mapped beer channels, excluding cancelled receipts and subtracting refunds.'),
    text('p','Choose a month to review its reconciliation status. For optional independent verification, enter the report totals, compare, then approve. The current month cannot be verified until it ends.'),
    el('div',{className:'fields'},month),button,review,feedback);
  if(pending.length) section.insertBefore(el('div',{className:'verification-months'},
    text('strong','Months available for review: '),...pending.map(r=>el('button',{type:'button',textContent:r.month.slice(0,7),onclick:()=>{
      monthInput.value=r.month.slice(0,7);button.click();
    }}))),month.parentElement===section?month:section.querySelector('.fields'));
  return section;
}

function accuracyChart(report) {
  const rows=report.series??[];
  if(!rows.length) return text('p','Aligned prediction series unavailable.');
  const series=[['actual_ml','Actual'],['recent_daily_rate_ml','Recent daily rate'],['historical_seasonal_ml','Historical seasonal']];
  const maximum=Math.max(1,...rows.flatMap(r=>series.map(([key])=>r[key])));
  const minimum=Math.min(0,...rows.flatMap(r=>series.map(([key])=>r[key])));
  const errorMax=Math.max(1,...rows.flatMap(r=>series.slice(1).map(([key])=>Math.abs(r[key]-r.actual_ml))));
  const ordered=[...rows].sort((a,b)=>a.month.localeCompare(b.month));
  const points=(key,error=false)=>ordered.map(r=>({date:r.month,value:Number.isFinite(r[key])&&(!error||Number.isFinite(r.actual_ml))?displayVolume(error?Math.abs(r[key]-r.actual_ml):r[key]):null}));
  const trend=forecastGraph(series.map(([key,label])=>({label,points:points(key),dashed:key!=='actual_ml'})),volumeSymbol(),ordered.length,{monthly:true,label:'Actual versus predicted monthly sales trend'});
  const errors=forecastGraph(series.slice(1).map(([key,label])=>({label:label+' error',points:points(key,true)})),volumeSymbol(),ordered.length,{monthly:true,label:'Monthly absolute forecast error trend'});
  return el('section',{className:'command-panel'},text('h4','Actual and predicted trends'),trend,
    text('h4','Absolute prediction error'),errors,
    el('details',{className:'editor'},text('summary','Actual versus predicted monthly sales'),
    text('p','Matched held-out months only; volume and absolute error in '+volumeSymbol()+'. '),
    ...rows.map(r=>el('section',{},text('h4',r.month.slice(0,7)),
      ...series.map(([key,label])=>el('div',{},text('p',label+': '+formatVolume(r[key])),
        el('meter',{min:minimum,max:maximum,value:r[key],ariaLabel:r.month+' '+label}),
        ...(key==='actual_ml'?[]:[text('p','Absolute error: '+formatVolume(Math.abs(r[key]-r.actual_ml))),
          el('meter',{min:0,max:errorMax,value:Math.abs(r[key]-r.actual_ml),ariaLabel:r.month+' '+label+' error'})]))))),
    table(['Month','Actual','Recent daily rate','Historical seasonal'],rows.map(r=>[r.month.slice(0,7),...series.map(([key])=>formatVolume(r[key]))]))));
}

async function historicalDashboard() {
  const history=await api('history/monthly/unified');
  const tabs=[['overview','Overview'],['seasonality','Seasonality'],['comparisons','Comparisons'],['explore','Explore Data'],['accuracy','Forecast Accuracy'],['verification','POS Verification']];
  const sections=Object.fromEntries(tabs.map(([key])=>[key,[]]));
  const tabBar=el('div',{className:'analytics-tabs',role:'tablist',ariaLabel:'Historical sales sections'});
  const content=el('div',{className:'analytics-content',role:'tabpanel',id:'analytics-panel'});
  let active='overview', request=0;
  const loaded=new Set();
  const token=generation;
  async function showTab(key,focus=false) {
    if(!sections[key]) key='overview';
    active=key;
    historyTab=key;
    window.history.replaceState(null,'','#historical-'+key);
    for(const button of tabBar.children){
      const selected=button.dataset.tab===key;
      button.setAttribute('aria-selected',String(selected));button.tabIndex=selected?0:-1;
      if(selected){content.setAttribute('aria-labelledby',button.id);if(focus)button.focus();}
    }
    const id=++request;
    const loader=lazy[key];
    if(loader&&!loaded.has(key)){
      content.replaceChildren(text('p','Loading…'));
      try {await loader();loaded.add(key);}
      catch(error){if(id===request&&generation===token)content.replaceChildren(text('p',error.message),el('button',{type:'button',textContent:'Retry',onclick:()=>showTab(key)}));return;}
    }
    if(id===request&&generation===token)content.replaceChildren(...sections[key]);
  }
  const lazy={};
  for(const [key,label] of tabs){
    const button=el('button',{type:'button',role:'tab',id:'analytics-tab-'+key,textContent:label,onclick:()=>showTab(key)});
    button.dataset.tab=key;button.setAttribute('aria-controls','analytics-panel');tabBar.append(button);
  }
  tabBar.addEventListener('keydown',event=>{
    const keys=['ArrowLeft','ArrowRight','Home','End'];if(!keys.includes(event.key))return;
    event.preventDefault();const index=tabs.findIndex(([key])=>key===active);
    const next=event.key==='Home'?0:event.key==='End'?tabs.length-1:(index+(event.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length;
    showTab(tabs[next][0],true);
  });
  function workspace(){
    const hash=location.hash.match(/^#historical-(\w+)$/)?.[1];
    void showTab(hash&&sections[hash]?hash:historyTab);
    return [el('header',{className:'analytics-heading'},text('h2','Historical sales dashboard'),text('p','Sales performance and seasonal intelligence')),tabBar,
      text('p','Last successful POS sync: '+formatTimestamp(history.last_successful_sync)),content];
  }
  const rows = history.rows;
  const channels = [['taproom','Taproom draft','taproom_ml'],['distribution_keg','Distribution kegs','distribution_keg_ml'],['distribution_can','Distribution cans','distribution_can_ml']];
  let nodes=sections.overview;
  if (!rows.length) {nodes.push(text('p','Import historical sales to see trends.'));sections.verification.push(historyVerification(rows));for(const key of ['seasonality','comparisons','explore','accuracy'])sections[key].push(text('p','Import historical sales to see trends.'));return workspace();}
  nodes.push(text('p','Observed sales include imported history and mapped POS receipts. Imported totals take precedence for overlapping months.')); 
  const posRows=rows.map(r=>r.pos_observation||(r.source==='pos'?r:null)).filter(Boolean);
  const latestDay=posRows.map(r=>r.last_receipt_day).filter(Boolean).sort().at(-1);
  nodes.push(text('p','Latest POS receipt date: '+(latestDay||'No receipts observed')));
  const pendingCount=rows.filter(r=>r.source==='pos'&&r.status==='unverified').length;
  const reconciledCount=rows.filter(r=>r.status==='reconciled').length;
  nodes.push(el('div',{className:'editor verification-entry'},text('h3','POS verification'),
    text('p',pendingCount+' completed POS months need attention. '+reconciledCount+' automatically reconciled; independent verification is optional.'),
    el('button',{type:'button',className:'primary',textContent:'Review and verify POS months',onclick:async()=>{await showTab('verification');document.getElementById('pos-verification')?.querySelector('input')?.focus();}})));
  if (history.invalid_receipts) nodes.push(text('p','Invalid POS receipts: '+history.invalid_receipts));
  const byMonth = new Map(rows.map(r=>[r.month,r]));
  const complete = r=>['complete','reconciled'].includes(r.status);
  const source = r=>r.source==='csv'?'Imported CSV':'Loyverse POS';
  const coverage = r=>r.source==='csv'?'Imported month':(r.first_receipt_day||'Unknown')+' to '+(r.last_receipt_day||'Unknown');
  const years = [...new Set(rows.map(r=>r.month.slice(0,4)))].sort();
  const total = rows.reduce((sum,r)=>sum+r.total_ml,0);
  const latestYear=years.at(-1);
  const latestRows=rows.filter(r=>r.month.startsWith(latestYear+'-'));
  const currentTotal=latestRows.reduce((sum,r)=>sum+r.total_ml,0);
  const monthToDate=latestRows.filter(r=>r.status==='partial').reduce((sum,r)=>sum+r.total_ml,0);
  const kpis=[ [latestYear+' observed sales',formatVolume(currentTotal)],['Month to date',formatVolume(monthToDate)],['Months with data',String(rows.length)],['Months needing attention',String(pendingCount)] ];
  nodes.unshift(el('div',{className:'analytics-kpis'},...kpis.map(([label,value],i)=>el('div',{className:'analytics-kpi'+(i===3&&pendingCount?' analytics-warning':'')},text('h3',label),text('strong',value)))));
  nodes.push(text('p',rows.length+' months with data · '+formatVolume(total)+' observed net sales'));
  nodes=sections.seasonality;
  const peak=Math.max(1,...rows.map(r=>Math.abs(r.total_ml)));
  const months=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  const heatmap=table(['Year',...months],years.map(year=>[year,...months.map((_,i)=>{
    const key=year+'-'+String(i+1).padStart(2,'0')+'-01';
    const r=byMonth.get(key);
    if(!r) return text('span','Missing');
    const label=r.status==='reconciled'?'Reconciled':r.status==='complete'?(r.source==='csv'?'Imported':r.confidence==='independently_verified'?'Verified':'Complete'):r.status==='partial'?'Month to date':'Needs review';
    const color=r.status==='reconciled'?'reconciled':complete(r)?'complete':r.status==='partial'?'mtd':'unverified';
    const cell=el('span',{className:'seasonal-cell seasonal-'+color,
      title:label+' · '+formatVolume(r.total_ml)+' · '+source(r)},text('strong',formatVolume(r.total_ml)),...(r.source==='pos'?[text('small',label)]:[]));
    cell.style.backgroundColor='color-mix(in srgb, var(--seasonal-color) '+Math.round(12+45*Math.abs(r.total_ml)/peak)+'%, transparent)';
    return cell;
  })]));
  nodes.push(el('section',{className:'editor seasonal-heatmap'},text('h3','Seasonal sales heatmap'),
    text('p','All observed net sales in '+volumeSymbol()+'. Shading indicates absolute volume, not growth. Month to date and unverified months are included but marked separately.'),
    el('div',{className:'seasonal-legend'},...['Imported / verified','Reconciled','Needs review','Month to date'].map((label,i)=>el('span',{className:'seasonal-'+['complete','reconciled','unverified','mtd'][i]},label)),text('span','Missing = no data')),heatmap));
  nodes=sections.overview;
  const annual=years.map(year=>{
    const group=rows.filter(r=>r.month.startsWith(year+'-'));
    const sum=(predicate)=>group.filter(predicate).reduce((total,r)=>total+r.total_ml,0);
    return {year,group,complete:sum(r=>r.status==='complete'),reconciled:sum(r=>r.status==='reconciled'),unverified:sum(r=>!complete(r)&&r.status!=='partial'),mtd:sum(r=>r.status==='partial'),total:sum(()=>true)};
  });
  const annualScale=Math.max(1,...annual.map(a=>Math.abs(a.complete)+Math.abs(a.reconciled)+Math.abs(a.unverified)+Math.abs(a.mtd)));
  nodes.push(el('section',{className:'editor annual-observed'},text('h3','Annual observed volumes'),
    text('p','Total includes imported, verified, automatically reconciled, unresolved and current-month observations. Negative net volumes are shown in the table; the chart uses absolute segment lengths.'),
    ...annual.map(a=>el('div',{className:'annual-sales-row'},text('strong',a.year),
      el('div',{className:'annual-sales-track'},...['complete','reconciled','unverified','mtd'].map(k=>{
        const segment=el('span',{className:'seasonal-'+k,title:k+': '+formatVolume(a[k])});
        segment.style.width=100*Math.abs(a[k])/annualScale+'%';return segment;
      })),text('strong',formatVolume(a.total)))),
    el('details',{},text('summary','Annual volume details'),table(['Year','Months with data','Imported / verified volume','Reconciled volume','Needs review volume','Month to date',...channels.map(c=>c[1]),'Total observed'],annual.map(a=>[
      a.year,a.group.length,formatVolume(a.complete),formatVolume(a.reconciled),formatVolume(a.unverified),formatVolume(a.mtd),
      ...channels.map(c=>formatVolume(a.group.reduce((sum,r)=>sum+r[c[2]],0))),formatVolume(a.total)])))));
  sections.verification.push(historyVerification(rows));
  nodes=sections.comparisons;
  // Compare only contiguous complete January-through-cutoff periods, never partial months.
  const ytd = years.map(year=>{
    const previousYear = String(Number(year)-1);
    let months=0, currentTotal=0, previousTotal=0;
    for (let m=1;m<=12;m++) {
      const suffix='-'+String(m).padStart(2,'0')+'-01';
      const a=byMonth.get(year+suffix), b=byMonth.get(previousYear+suffix);
      if (!a || !b || !complete(a) || !complete(b)) break;
      months++; currentTotal+=a.total_ml; previousTotal+=b.total_ml;
    }
    return [year,months?'Jan–'+String(months).padStart(2,'0'):'No comparable period',
      months?formatVolume(currentTotal):'—',months?formatVolume(previousTotal):'—',
      months && previousTotal>0?((currentTotal/previousTotal-1)*100).toFixed(1)+'%':'Unavailable'];
  });
  nodes.push(text('h3','Comparable year-to-date sales'),
    text('p','Only consecutive imported, reconciled or verified months from January in both years are compared. Missing or unresolved months end the comparison.'),
    table(['Year','Matched period','Current volume','Prior volume','YTD change'],ytd));
  const previous = row=>byMonth.get(String(Number(row.month.slice(0,4))-1)+row.month.slice(4));
  const yoy = row=> {
    const prior=previous(row);
    return !prior || !complete(row) || !complete(prior) || prior.total_ml<=0 ? 'Not comparable' : ((row.total_ml/prior.total_ml-1)*100).toFixed(1)+'%';
  };
  nodes.push(text('h3','Monthly sales and year-over-year comparison'),table(['Month','Source','Status','Observed dates',...channels.map(c=>c[1]),'Total','YoY total'],rows.map(r=>[r.month.slice(0,7),source(r),r.confirmed_zero?'confirmed zero':r.status,coverage(r),...channels.map(c=>formatVolume(r[c[2]])),formatVolume(r.total_ml),yoy(r)])));
  const pairs=rows.filter(r=>complete(r)&&previous(r)&&complete(previous(r)));
  const comparison=el('section',{className:'editor historical-comparison'},text('h3','Matched monthly sales comparison'),
    text('p','Only imported, reconciled or verified same-month pairs are shown; volumes in '+volumeSymbol()+'.'));
  if(!pairs.length) comparison.append(text('p','No comparable complete month pairs.'));
  else {
    const min=Math.min(0,...pairs.flatMap(r=>[r.total_ml,previous(r).total_ml]));
    const max=Math.max(1,...pairs.flatMap(r=>[r.total_ml,previous(r).total_ml]));
    for(const r of pairs) {
      const prior=previous(r), label=r.month.slice(0,7);
      comparison.append(el('section',{},text('h4',label),
        text('p','Current: '+formatVolume(r.total_ml)),el('meter',{min,max,value:r.total_ml,ariaLabel:label+' current matched volume'}),
        text('p','Prior year: '+formatVolume(prior.total_ml)),el('meter',{min,max,value:prior.total_ml,ariaLabel:label+' prior matched volume'})));
    }
  }
  nodes.push(comparison);
  const diagnosticRows = rows.map(r=>r.pos_observation || (r.source==='pos'?r:null)).filter(Boolean);
  if (diagnosticRows.length) sections.verification.push(text('h3','POS receipt diagnostics'),table(['Month','Observed net POS volume','Unmapped lines','Invalid lines'],diagnosticRows.map(r=>[r.month.slice(0,7),formatVolume(r.total_ml),r.unmapped_lines,r.invalid_lines])));
  const minimum = Math.min(0,...rows.map(r=>r.total_ml));
  const maximum = Math.max(1,...rows.map(r=>r.total_ml));
  nodes.push(text('h3','Monthly volume trend'),el('div',{className:'editor'},...rows.map(r=>el('div',{},text('span',r.month.slice(0,7)+' · '+formatVolume(r.total_ml)),el('meter',{min:minimum,max:maximum,value:r.total_ml,ariaLabel:r.month.slice(0,7)+' sold volume'})))));
  const channelChart=el('section',{className:'editor channel-stacks'},text('h3','Monthly sales by measured channel'),
    text('p','Positive sales stack to the right; negative net volumes stack to the left. Incomplete months show observed volumes only.'));
  const colors=['#2563eb','#059669','#d97706'];
  const magnitude=(r,sign)=>channels.reduce((sum,c)=>sum+(Number.isFinite(r[c[2]])?Math.max(0,sign*r[c[2]]):0),0);
  const scale=Math.max(1,...rows.flatMap(r=>[magnitude(r,1),magnitude(r,-1)]));
  for(const r of rows){
    const label=r.month.slice(0,7);
    const bar=el('div',{});bar.style.display='flex';bar.style.minHeight='1rem';
    for(const sign of [-1,1]){
      const half=el('div',{});half.style.cssText='display:flex;width:50%;'+(sign<0?'justify-content:flex-end;border-right:1px solid currentColor;':'');
      channels.forEach((c,i)=>{
        const v=r[c[2]];
        if(!Number.isFinite(v)||sign*v<=0)return;
        const segment=el('span',{title:c[1]+': '+formatVolume(v)});
        segment.style.cssText='background:'+colors[i]+';width:'+100*Math.abs(v)/scale+'%';
        half.append(segment);
      });
      bar.append(half);
    }
    channelChart.append(text('h4',label+' · '+r.status),bar,
      text('p',channels.map(c=>c[1]+': '+(Number.isFinite(r[c[2]])?formatVolume(r[c[2]]):'Unavailable')).join(' · ')));
  }
  nodes.push(channelChart);
  nodes=sections.explore;
  const start=field('From month','from','month',rows[0].month.slice(0,7));
  const end=field('Through month','through','month',rows.at(-1).month.slice(0,7));
  const selectedChannel=field('Sales channel','channel','select','total_ml',[['total_ml','All channels'],...channels.map(c=>[c[2],c[1]])]);
  const selectedSource=field('Sales source','source','select','all',[['all','All sources'],['csv','Imported CSV'],['pos','Loyverse POS']]);
  const selectedCoverage=field('Month coverage','coverage','select','all',[['all','All months'],['complete','Imported / reconciled / verified'],['incomplete','Incomplete / needs review'],['reconciled','Automatically reconciled only'],['verified','Independently verified only']]);
  const filteredOutput=el('div',{});
  let displayed=[], channel='total_ml';
  const download=el('button',{type:'button',textContent:'Export filtered CSV',onclick:()=>{
    const header='month,source,status,channel,volume_ml,prior_year_volume_ml';
    const csv=[header,...displayed.map(r=>[r.month,r.source,r.status,channel,r[channel],comparablePrior(r)?.[channel]??''].join(','))].join('\n')+'\n';
    const url=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
    el('a',{href:url,download:'brewforecast-historical-sales.csv'}).click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }});
  const comparablePrior=r=>{
    const prior=previous(r);
    return prior&&complete(r)&&complete(prior)?prior:null;
  };
  function filterHistory() {
    const from=start.querySelector('input').value, through=end.querySelector('input').value;
    const selected=selectedSource.querySelector('select').value;
    const selectedMonthCoverage=selectedCoverage.querySelector('select').value;
    channel=selectedChannel.querySelector('select').value;
    displayed=rows.filter(r=>(!from||r.month.slice(0,7)>=from)&&(!through||r.month.slice(0,7)<=through)&&(selected==='all'||r.source===selected)&&
      (selectedMonthCoverage==='all'||(selectedMonthCoverage==='complete'?complete(r):selectedMonthCoverage==='reconciled'?r.status==='reconciled':selectedMonthCoverage==='verified'?r.confidence==='independently_verified':!complete(r))));
    download.disabled=!displayed.length;
    if(!displayed.length) {
      filteredOutput.replaceChildren(text('p','No months match the selected filters.'));
      return;
    }
    const values=displayed.flatMap(r=>[r[channel],comparablePrior(r)?.[channel]??0]);
    const min=Math.min(0,...values), max=Math.max(1,...values);
    filteredOutput.replaceChildren(text('p',displayed.length+' matching months · '+formatVolume(displayed.reduce((sum,r)=>sum+r[channel],0))+' observed net volume'),
      table(['Month','Source','Coverage','Selected volume','Comparable prior year'],displayed.map(r=>[r.month.slice(0,7),source(r),r.status,formatVolume(r[channel]),comparablePrior(r)?formatVolume(comparablePrior(r)[channel]):'Not comparable'])),
      el('div',{className:'editor'},...displayed.map(r=>el('div',{},
        text('strong',r.month.slice(0,7)+' · '+r.status),
        text('p','Current: '+formatVolume(r[channel])),
        el('meter',{min,max,value:r[channel],ariaLabel:r.month.slice(0,7)+' filtered volume'}),
        ...(comparablePrior(r)?[text('p','Prior year: '+formatVolume(comparablePrior(r)[channel])),el('meter',{min,max,value:comparablePrior(r)[channel],ariaLabel:r.month.slice(0,7)+' comparable prior year'})]:[text('p','Prior year not comparable')])))));
  }
  for(const control of [start,end,selectedChannel,selectedSource,selectedCoverage]) control.addEventListener('change',filterHistory);
  filterHistory();
  nodes.push(text('h3','Explore historical sales'),text('p','Filters apply to this comparison and export only. Prior-year reference uses the reconciled history regardless of source filter; only complete matched months are compared.'),
    el('div',{className:'editor'},el('div',{className:'fields'},start,end,selectedChannel,selectedSource,selectedCoverage),download),filteredOutput);
  lazy.seasonality=async()=>{
  const seasonal=await api('history/monthly/seasonality');
  const nodes=[];
  nodes.push(text('h3','Historical seasonal factors'),text('p','1.00 = normal demand. Complete historical years anchor the model; eligible completed months from incomplete years contribute after at least three observed months. Factors are not standalone beer forecasts.'));
  for (const [key,label] of channels) {
    const profile=seasonal.profiles[key];
    nodes.push(text('h4',label),text('p',profile.factors?'Years: '+profile.years.join(', '):'Unavailable: '+profile.status.replaceAll('_',' ')));
    if (profile.factors) {
      const max=Math.max(1,...profile.factors);
      nodes.push(el('div',{className:'analytics-factor-chart'},...profile.factors.map((factor,i)=>{
        const years=profile.month_years?.[i]??profile.years;
        const detail=months[i]+': '+factor.toFixed(2)+'× · Years: '+years.join(', ');
        const bar=el('span',{className:'analytics-factor-bar',title:detail});
        bar.style.height=100*factor/max+'%';
        return el('div',{title:detail,tabIndex:0,ariaLabel:detail},text('small',factor.toFixed(2)+'×'),el('div',{className:'analytics-factor-track'},bar),text('small',months[i]),text('small',years.length+' yrs'));
      })));
    }
  }
  sections.seasonality.push(...nodes);
  };
  lazy.accuracy=async()=>{
  const backtest=await api('history/monthly/backtest');
  const nodes=[];
  nodes.push(text('h3','Historical forecast accuracy'),text('p','Rolling one-month-ahead validation on identical observed months. Positive bias means overprediction. This evaluates aggregate monthly models, not individual beer forecasts.'));
  for (const [key,label] of channels) {
    const report=backtest.profiles[key];
    nodes.push(text('h4',label));
    if (!report.models) {
      nodes.push(text('p','Insufficient comparable months for backtesting.'));
    } else {
      nodes.push(text('p','Preferred model: '+report.preferred_model.replaceAll('_',' ')),
        table(['Model','Months','MAE','WAPE','Bias'],Object.entries(report.models).map(([name,m])=>[
          name.replaceAll('_',' '),m.observations,formatVolume(m.mae_ml),m.wape_pct===null?'Unavailable':m.wape_pct.toFixed(1)+'%',formatVolume(m.bias_ml)])),accuracyChart(report));
    }
  }
  sections.accuracy.push(...nodes);
  };
  return workspace();
}

async function posMonitor() {
  const [worker,history]=await Promise.allSettled([api('worker/status'),api('pos/history')]);
  const w=worker.status==='fulfilled'?worker.value:{state:'unavailable',jobs:{}};
  const h=history.status==='fulfilled'?history.value:null;
  const job=w.jobs?.['POS sync'];
  const age=w.heartbeat_at?Date.now()-Date.parse(w.heartbeat_at):NaN;
  const freshness=Number.isFinite(age)&&age>=-60000?(age>180000?'Heartbeat older than 3 minutes':'Recent heartbeat'):'Heartbeat unavailable';
  const nodes=[text('h2','POS monitoring'),text('p','Operational diagnostics only; no raw receipts or credentials. Timestamps are shown in your browser local time.'),
    table(['Worker metric','Value'],[
      ['Worker state',w.state],['Heartbeat',formatTimestamp(w.heartbeat_at)],['Heartbeat observation',freshness],
      ['Active job',w.active_job??'None reported'],['Last successful POS job',formatTimestamp(job?.last_success_at)],
      ['Last start',formatTimestamp(job?.last_started_at)],['Last finish',formatTimestamp(job?.last_finished_at)],['Next scheduled run',formatTimestamp(job?.next_run_at)],
      ['Consecutive failures',job?.consecutive_failures],['Last error category',job?.last_error_type],
      ['Last duration (ms)',job?.last_duration_ms],['Progress',w.active_job==='POS sync'?'Running; page-level progress unavailable':'Not reported']
    ])];
  if(!job) nodes.push(text('p','POS worker job unavailable or not configured.'));
  if(!h) return [...nodes,text('p','Receipt diagnostics unavailable.')];
  nodes.push(text('h3','Receipt coverage'),text('p',h.warning),
    table(['Receipt metric','Value'],[['Watermark',formatTimestamp(h.watermark)],['Freshness',h.sync_current?'Current':'Stale or missing'],
      ['Historical completeness',h.completeness],['First observed day',h.first_receipt_day],['Last observed day',h.last_receipt_day],
      ['Days with receipts',h.days_with_receipts],['Trailing receipt-free days',h.trailing_receipt_free_days],
      ...Object.entries(h.receipt_counts??{}).map(([k,v])=>[k,v])]),
    text('h3','Observed gaps (7 or more days)'),
    h.receipt_free_gaps?.length?table(['Start','End','Days'],h.receipt_free_gaps.map(g=>[g.start,g.end,g.days])):text('p','No long gaps reported; this does not verify completeness.'));
  return nodes;
}

async function operationalLogs() {
  const token = generation;
  const source = field('Log source','source','select','app',[['app','Application'],['worker','Worker']]);
  const severity = field('Log severity','level','select','',[['','All levels'],...['DEBUG','INFO','WARNING','ERROR','CRITICAL'].map(v=>[v,v])]);
  const live = field('Live refresh','live','checkbox',true);
  const output = el('div',{});
  const notice = el('p',{role:'status'});
  let rows=[], offset=0, next=null, busy=false, timer;
  const exportButton = el('button',{type:'button',textContent:'Export displayed logs',disabled:true,onclick:()=>{
    const url=URL.createObjectURL(new Blob([rows.map(r=>JSON.stringify(r)).join('\n')+'\n'],{type:'application/x-ndjson'}));
    const link=el('a',{href:url,download:'brewforecast-'+source.querySelector('select').value+'.jsonl'});
    link.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }});
  const older = el('button',{type:'button',textContent:'Older logs',disabled:true,onclick:()=>load(next)});
  const refresh = el('button',{type:'button',textContent:'Refresh logs',onclick:()=>load(0)});
  async function load(start=0) {
    if (busy || generation!==token) return;
    busy=true;
    refresh.disabled=true;
    older.disabled=true;
    try {
      const params=new URLSearchParams({limit:'100',offset:String(start)});
      const level=severity.querySelector('select').value;
      if(level) params.set('level',level);
      const data=await api('logs/'+source.querySelector('select').value+'?'+params);
      if(generation!==token) return;
      rows=data.records;
      offset=start;
      next=data.next_offset;
      output.replaceChildren(table(['Local time','Level','Event','Details'],rows.map(r=>[
        formatTimestamp(r.timestamp),r.level,r.event.replaceAll('_',' '),
        Object.entries(r).filter(([k])=>!['timestamp','level','event'].includes(k)).map(([k,v])=>k+': '+v).join(' · ')
      ])));
      notice.textContent=!data.available?'Log storage unavailable.':!rows.length?'No matching log records.':
        'Showing '+rows.length+' records from offset '+offset+(data.truncated?' · Limited recent file history':'')+(data.malformed?' · '+data.malformed+' malformed records skipped':'');
      exportButton.disabled=!rows.length;
      older.disabled=next===null;
    } catch(error) {
      rows=[]; next=null;
      output.replaceChildren();
      exportButton.disabled=true;
      notice.textContent=error.message;
    } finally { busy=false; refresh.disabled=false; }
  }
  function schedule() {
    clearTimeout(timer);
    if(generation!==token || !live.querySelector('input').checked) return;
    timer=setTimeout(async()=>{await load(0);schedule();},5000);
  }
  for(const control of [source,severity]) control.querySelector('select').addEventListener('change',async()=>{await load(0);schedule();});
  live.querySelector('input').addEventListener('change',schedule);
  await load();
  schedule();
  return [text('h2','Operational logs'),text('p','Newest first. Live refresh every five seconds; pause to inspect older records. Export contains only the displayed sanitized records.'),
    el('div',{className:'editor'},el('div',{className:'fields'},source,severity,live),refresh,older,exportButton),notice,output];
}

async function equipmentSettings() {
  const equipment=await api('production/equipment');
  const kinds=[['brewhouse','Brewhouse'],['fermenter','Fermenters'],['brite','Brite tanks']];
  const capacityField=value=>{
    const control=field('Capacity (US bbl)','capacity_bbl','number',value/volumeUnits.bbl.factor);
    const input=control.querySelector('input');
    input.step='any';input.min='0.001';
    return control;
  };
  const capacity=f=>Math.round(Number(f.capacity_bbl.value)*volumeUnits.bbl.factor);
  return [text('h2','Brewery equipment'),text('p','Configure capacity and active vessel counts. Add equipment to expand capacity; deactivate unused vessels rather than deleting historical records. Active reservations protect equipment from incompatible changes.'),
    el('div',{className:'command-kpis'},...kinds.map(([kind,label])=>el('article',{className:'command-kpi'},text('h3',label),
      text('strong',String(equipment.filter(e=>e.kind===kind&&e.active).length)),text('p','Active vessels')))),
    form('Add equipment',[field('Equipment name','name'),field('Equipment type','kind','select','fermenter',kinds),capacityField(Math.round(7*volumeUnits.bbl.factor)),field('Active','active','checkbox',true)],'Add equipment',f=>api('production/equipment','POST',{name:f.name.value,kind:f.kind.value,capacity_ml:capacity(f),active:f.active.checked})),
    ...kinds.map(([kind,label])=>el('section',{},text('h3',label),...equipment.filter(e=>e.kind===kind).map(e=>el('details',{className:'editor'},text('summary',e.name+' · '+(e.capacity_ml/volumeUnits.bbl.factor).toFixed(2)+' bbl'+(e.active?'':' · Inactive')),
      form('Equipment settings',[capacityField(e.capacity_ml),field('Active','active','checkbox',e.active)],'Save equipment',f=>api('production/equipment/'+e.id,'PUT',{capacity_ml:capacity(f),active:f.active.checked}))))))];
}

function settingsWorkspace() {
  const groups=[
    ['Brewery configuration',[['Beers','Beer configuration','Manage house and purchased beers, serving formats, lead times and inventory policies.'],['Brewery equipment','Brewery equipment','Configure brewhouse capacity, fermenters and brite tanks.']]],
    ['Point of sale',[['POS mappings','Product mappings','Map Loyverse variants to beer or exclude non-beer products.'],['POS monitor','POS synchronization','Inspect worker health and receipt synchronization.']]],
    ['Data and diagnostics',[['Historical import','Historical sales import','Preview and import monthly sales records.'],['Logs','Operational logs','Review synchronization and application diagnostics.']]]
  ];
  return [text('h2','Brewery settings'),text('p','Configure the brewery and manage its data. Changes are saved only in the individual settings forms.'),
    ...groups.map(([heading,items])=>el('section',{className:'command-section'},text('h3',heading),
      el('div',{className:'settings-grid'},...items.map(([view,label,description])=>el('article',{className:'command-panel settings-card'},
        text('h4',label),text('p',description),el('button',{type:'button',className:'primary',textContent:'Open '+label,onclick:()=>render(view)}))))))];
}

const views = {Overview:overview,'Settings home':settingsWorkspace,'Brewery equipment':equipmentSettings,'POS monitor':posMonitor,'Logs':operationalLogs,Forecasts:forecasts,Inventory:inventory,Beers:beers,'POS mappings':mappings,Production:production,'Historical import':historicalImport,'Historical sales':historicalDashboard};
const nav = el('nav',{className:'header-nav',ariaLabel:'Brewery operations'});
const groups = [
  ['Beers & Inventory',['Inventory','Forecasts']],
  ['Production',['Production']],
  ['Analytics',['Historical sales']],
  ['Settings',['Settings home','Brewery equipment','Beers','POS mappings','POS monitor','Historical import','Logs']]
];
const viewButton = name => el('button',{type:'button',className:'nav-view',textContent:name==='Overview'?'Dashboard':name,onclick:()=>{
  for(const group of nav.querySelectorAll('details')) group.open=false;
  render(name,false,true);
}});
nav.append(viewButton('Overview'));
for(const [label,names] of groups){
  if(names.length===1 && label===names[0]) { nav.append(viewButton(names[0])); continue; }
  const menu=el('details',{className:'nav-group'});
  const summary=text('summary',label);
  menu.append(summary,el('div',{className:'nav-options'},...names.map(viewButton)));
  menu.addEventListener('toggle',()=>{
    if(menu.open) for(const other of nav.querySelectorAll('details')) if(other!==menu) other.open=false;
  });
  nav.append(menu);
}
nav.append(el('button',{type:'button',className:'nav-refresh',textContent:'Refresh',onclick:()=>render(current)}));
document.addEventListener('click',event=>{
  if(!nav.contains(event.target)) for(const group of nav.querySelectorAll('details')) group.open=false;
});
nav.addEventListener('keydown',event=>{
  if(event.key==='Escape'){
    const opened=nav.querySelector('details[open]');
    if(opened){opened.open=false;opened.querySelector('summary').focus();}
  }
});
async function render(name, keepStatus = false, focusWorkspace = false) {
  current = name;
  if(name!=='Historical sales'&&location.hash.startsWith('#historical-'))window.history.replaceState(null,'',location.pathname+location.search);
  const token = ++generation;
  for (const button of nav.querySelectorAll('.nav-view')) button.setAttribute('aria-pressed',String(button.textContent===(name==='Overview'?'Dashboard':name)));
  for (const group of nav.querySelectorAll('details')) group.classList.toggle('active',Boolean(group.querySelector('[aria-pressed="true"]')));
  panel.replaceChildren(text('p','Loading…'));
  if (!keepStatus) status.textContent = '';
  try {
    const nodes = await views[name]();
    if (token === generation) {
      panel.replaceChildren(...nodes);
      if(focusWorkspace){
        const heading=panel.querySelector('h2');
        if(heading){heading.setAttribute('tabindex','-1');heading.focus();}
        else {panel.setAttribute('tabindex','-1');panel.focus();}
      }
    }
  } catch (error) {
    if (token === generation) panel.replaceChildren(el('p',{className:'warning',textContent:error.message}));
  }
}
if (readBuildInfo()?.edition === 'offline' || location.protocol === 'file:') {
  main.append(text('p','The live BrewForecast server is required for inventory and forecasts.'));
} else {
  document.getElementById('navigation').append(nav);
  main.append(status,panel);
  render(/^#historical-\w+$/.test(location.hash)?'Historical sales':current);
}
document.body.dataset.ready = 'true';
