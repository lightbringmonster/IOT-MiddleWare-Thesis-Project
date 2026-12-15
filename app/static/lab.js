"use strict";

// 路由只会选择查询对象。只有 post() 能改变实验或发送 MQTT 消息。
const $ = id => document.getElementById(id);
const icons = {
  expand: '<path d="M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.4 9a2.7 2.7 0 1 1 4.4 2.2c-1.2.8-1.8 1.2-1.8 2.6m0 3h.01"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  play: '<path d="M6 4.7a1 1 0 0 1 1.5-.9l12 7.3a1 1 0 0 1 0 1.8l-12 7.3a1 1 0 0 1-1.5-.9Z" fill="currentColor" stroke="none"/>',
  power: '<path d="M12 3v9m-5-6a8.5 8.5 0 1 0 10 0"/>',
  off: '<path d="M12 3v6M6.5 6.5a8.5 8.5 0 1 0 12 12M17 6a8.6 8.6 0 0 1 3 8M3 3l18 18"/>',
  download: '<path d="M12 3v12m-4-4 4 4 4-4M4 16v4h16v-4"/>',
  copy: '<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M15 5V3H3v12h2"/>',
  refresh: '<path d="M20 5v5h-5m-11 9v-5h5M20 10a8.5 8.5 0 0 0-15-3m-1 7a8.5 8.5 0 0 0 15 3"/>',
  down:'<path d="m6 9 6 6 6-6"/>',
  right:'<path d="m9 6 6 6-6 6"/>',
  return:'<path d="M20 12H4m6-6-6 6 6 6"/>',
  close:'<path d="m6 6 12 12M18 6 6 18"/>',
  upload:'<path d="M12 17V3M7 8l5-5 5 5M4 14v6h16v-6"/>',
  broker:'<rect x="3" y="4" width="18" height="6" rx="1.5"/><rect x="3" y="14" width="18" height="6" rx="1.5"/><path d="M7 7h.1M7 17h.1"/>',
  radio:'<circle cx="12" cy="12" r="2"/><path d="M8 7a6.5 6.5 0 0 0 0 10m8 0a6.5 6.5 0 0 0 0-10M5 4a10.5 10.5 0 0 0 0 16m14 0a10.5 10.5 0 0 0 0-16"/>',
  eraser:'<path d="m4 11 8.5-8.5 8 8L11 20H8l-6-6Zm3-3 8 8m-4 4h10"/>',
  leave:'<path d="M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5"/>',
  empty:'<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M7 21h10M12 17v4M7 10h2l2-3 2 6 2-3h2"/>',
  warning:'<path d="M12 3 2 20h20ZM12 9v4m0 3h.1"/>',
  clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l4 2"/>',
};
function icon(name) {
  return '<span data-icon="' + name + '" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' + icons[name] + '</svg></span>';
}
document.querySelectorAll("[data-icon]").forEach(el => el.outerHTML = icon(el.dataset.icon));
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const tm = value => value ? value.slice(11,23) : "—";
const full = value => value ? value.slice(0,23).replace("T"," ") : "—";
const from = {simulator:"模拟排风扇", serial:"串口网关"};
const valueText = {ON:"开启",OFF:"关闭",CLEAR:"空消息",INVALID:"格式异常"};
const typeIcon = {receive:"download", publish:"upload", subscribe:"radio", error:"warning",window:"clock", leave:"leave"};
const flagText = e => e.flag === 1 ? "1" : e.flag === 0 ? "0" : "—";
const clock = t => t ? '<time>' + esc(tm(t).slice(0,8)) + '<span class="ms">' + esc(tm(t).slice(8)) + '</span></time>' : "—";
const badge = (text, style="") => '<span class="badge '+style+'">'+esc(text)+'</span>';
const runName = id => "R"+String(id).padStart(2,"0");
const set = (id,t) => $(id).textContent = t;
const show = (id,visible) => $(id).hidden = !visible;
const listen = (id,fn) => $(id).addEventListener("click",fn);
const html = (id,s) => { if ($(id)._last !== s) { $(id).innerHTML=s; $(id)._last=s; } };
const baseToken = document.querySelector('meta[name="lab-token"]').content;
let session, state, sys, toastTimer, busy=false, loading=false, refreshAgain=false;
let historyOnly=false, archive=null, who="", kind="", pageStack=[], runPages=[];
let signature="", lastPublication=null, manualHidden=false, frozen=false;
function toast(message, failure=false) {
  clearTimeout(toastTimer);
  $("toast").classList.toggle("failure",failure);
  set("toast",message); show("toast",true);
  toastTimer=setTimeout(()=>show("toast",false),failure?6500:2700);
}
function age(stamp) {
  if (!stamp) return "—";
  const seconds=Math.floor((Date.now()-Date.parse(stamp))/1000);
  if (!Number.isFinite(seconds)) return "时间无效";
  if (seconds < -1) return "时钟有偏差";
  if (seconds < 1) return "刚刚";
  if (seconds < 60) return seconds+" 秒前";
  if (seconds < 3600) return Math.floor(seconds/60)+" 分钟前";
  if (seconds < 86400) return Math.floor(seconds/3600)+" 小时前";
  return Math.floor(seconds/86400)+" 天前";
}
function method(e) {
  if(e.kind==="receive") return e.flag ? "订阅补发" : "实时转发";
  if(e.kind==="publish") return e.state==="CLEAR"?"清除请求":e.flag?"保留发布":"普通发布";
  return "—";
}
function inDemo() {
  return sys?.demo && ["checking","ready","hold"].includes(sys.demo.phase);
}
function enabled() {
  const locked = busy || !state || frozen || !!archive || !!inDemo() || sys?.pending>0 || sys?.blocked;
  for(const id of ["on","off","join","clear","retain"]) $(id).disabled=locked;
  $("new").disabled=busy||frozen||!!inDemo()||!state;
  $("demo").disabled=$("new").disabled;
  $("pause").disabled=$("stop").disabled=busy;
  for (const el of document.querySelectorAll("[data-leave]")) el.disabled=locked;
}
async function api(path, data=null) {
  const opts={cache:"no-store",signal:AbortSignal.timeout(12000)};
  if(data) Object.assign(opts,{method:"POST",headers:{"Content-Type":"application/json","X-Lab-Token":session?.token||baseToken},body:JSON.stringify(data)});
  const r=await fetch("/api/"+path,opts);
  const x=await r.json();
  if(!r.ok) throw Object.assign(new Error(x.message||"服务暂不可用"),{data:x,status:r.status});
  return x;
}
function systemInfo(x, database) {
  sys=x;
  $("broker-dot").className=x?.broker?"online":"offline";
  $("db-dot").className=database?"online":"offline";
  $("health").title="Mosquitto "+(x?.broker?"运行中":"不可用")+"，MySQL "+(database?"可用":"不可用");
  const msg=x?.blocked?"本地暂存失败，记录可能不完整。请检查运行日志。":
    x?.pending?x.pending+" 条事件等待写入 MySQL，恢复后会自动补写。":
    x&&!x.broker?"Mosquitto 已停止。请恢复代理后重新加入监控，历史记录仍可查询。":
    x?.error||"";
  show("pending",!!msg);set("pending",msg);
}
function query() {
  const q=new URLSearchParams();
  if(archive) q.set("run",archive);
  if(who) q.set("who",who);
  if(kind) q.set("kind",kind);
  return q;
}
function resetFilters() {
  who=""; kind=""; pageStack=[]; signature="";
}
function updateFilters() {
  for (const btn of $("filters").querySelectorAll("button")) btn.setAttribute("aria-pressed",String(btn.dataset.kind===kind));
  $("observer-filter").value=who;
}
async function refresh() {
  if(loading){refreshAgain=true;return;}
  loading=true;
  const locationKey=location.hash;
  try{
    if(!session) session=await api("session");
    if(historyOnly) {
      const x=await api("runs?before="+(runPages.at(-1)||""));
      if(locationKey!==location.hash)return;
      const st=await api("status");
      systemInfo(st,true);renderRuns(x);
    }else{
      const q=query(), exportQuery=query();
      if(pageStack.length) q.set("before",pageStack.at(-1));
      const x=await api("snapshot?"+q);
      if(locationKey!==location.hash)return;
      if(session.service_id!==x.system.service_id)session=await api("session");
      if(state && state.id!==x.id && (who||kind||pageStack.length)){
        resetFilters();refreshAgain=true;return;
      }
      state=x;
      systemInfo(x.system,true);
      exportQuery.set("run",x.id);
      $("export").href="/api/export?"+exportQuery;
      render();
    }
    show("fault",false);frozen=false;
  }catch(e){
    frozen=true;
    systemInfo(e.data?.system||null,false);
    set("fault",(e.data?.message||"实验站暂时无法连接，请检查本机服务。")+(state?" 现有画面为上次读取结果。":""));
    show("fault",true);
  }finally{
    loading=false;enabled();
    if(refreshAgain){refreshAgain=false;void refresh();}
  }
}
async function post(op,extra={}) {
  if(busy||!state||archive||historyOnly)return;
  busy=true;enabled();
  try{
    const prev=state.id;
    const x=await api("action",{op,run:prev,...extra});
    if(x.active!==prev){resetFilters();manualHidden=false;$("retain").checked=true;$("watch-list").scrollTop=0;}
    if(op==="join")$("watch-list").dataset.move="bottom";
    toast(x.message);
  }catch(e){
    if(e.status===403)session=null;
    toast(e.data?.message||"请求结果未知。请先核对事件记录，再决定是否重试。",true);
  }finally{
    busy=false;
    await refresh();
    setTimeout(refresh,240);
  }
}
function render(){
  const s=state, active=!archive, pub=s.publication, retained=s.retention;
  set("run-name",s.name);set("topic",s.topic);
  set("title",active?"保留消息实验台":"实验记录");
  set("n-publish",s.counts.publish);set("n-receive",s.counts.receive);
  set("watch-count",active?sys.live.length:s.observers.length);
  set("source",pub?.source ? from[pub.source] : "模拟排风扇");
  set("device-value",pub?pub.state==="CLEAR"?"清除请求":valueText[pub.state]:"未上报");
  set("reported",pub?(pub.state==="CLEAR"?"确认 ":"上次上报 ")+tm(pub.reported_at||pub.stamp).slice(0,8):"等待首次上报");
  if(pub&&inDemo()&&!archive)$("retain").checked=!!pub.flag;
  document.querySelector(".mode").hidden=!!archive;
  $("fan-art").classList.toggle("spinning",!!(active&&pub?.state==="ON"));
  $("fan-art").title="模拟设备图示仅反映本轮最后一次发布，不能证明设备在线。";
  set("retained-value",retained?retained.state==="CLEAR"?"已清除":valueText[retained.state]:"暂无记录");
  set("retained-note",retained?"代理确认于 "+tm(retained.stamp).slice(0,8):"还没有保留发布");
  const key=s.id+":"+pub?.id;
  if(active&&lastPublication &&lastPublication!==key&&pub){
    const relay=document.querySelector(".relay");
    relay.classList.remove("pulse");void relay.offsetWidth;relay.classList.add("pulse");
  }
  lastPublication=key;
  const warn=retained && retained.state!=="CLEAR" && pub && pub.state!==retained.state;
  const delayed=s.observers.some(o=>o.last?.flag&&o.last.reported_at&&Date.now()-Date.parse(o.last.reported_at)>60000);
  const msg=warn?"普通发布没有覆盖保留值。上次发布为「"+valueText[pub.state]+"」，新订阅仍可能收到「"+valueText[retained.state]+"」。":
    delayed?"有补发消息的上报时间已超过 1 分钟，当前设备状态待确认。":
    active&&s.observers.length&&!sys.live.length?"本轮没有正在监听的监控端，以下为历史记录。加入监控可建立新订阅。":"";
  show("insight",!!msg&&active);set("insight",msg);
  renderDemo();
  const sig=[s.id,archive,s.revision,who,kind,pageStack.at(-1),sys.live.join(","),s.events[0]?.id].join(":");
  if(signature!==sig){
    signature=sig;
    html("observer-filter",'<option value="">所有监控端</option>'+s.observers.map(o=>'<option value="'+o.who+'">监控端 '+o.who+'</option>').join(""));
    updateFilters();
    html("watch-list",s.observers.map(observerCard).join("")||'<div class="empty-lead">'+icon("empty")+'<strong>还没有监控端</strong><p>'+(active?"先发布一条状态，再加入监控，观察能否收到。":"本轮未建立订阅。")+'</p></div>');
    if($("watch-list").dataset.move==="bottom"||inDemo()){$("watch-list").scrollTop=$("watch-list").scrollHeight;delete $("watch-list").dataset.move;}
    html("events",s.events.map(eventRow).join(""));
    show("empty",!s.events.length);
    html("empty",s.revision?'<strong>没有符合条件的事件</strong>试试其他监控端或事件类型。':'<strong>等待第一条事件</strong>发布状态或加入监控后，实际记录会出现在这里。');
    pager("pager",s.more,pageStack,s.events.at(-1)?.id);
  }
  for(const o of s.observers){
    const time=$("age-"+o.who);
    if(time){
      if(o.last?.reported_at) time.textContent=active?"上报于 "+age(o.last.reported_at):"上报于 "+tm(o.last.reported_at);
      else if(o.last) time.textContent=o.last.size===0?"收到零字节消息":"载荷未识别";
      else if(o.window) time.textContent="前 3 秒无消息";
      else time.textContent=active&&sys.live.includes(o.who)?"等待消息…":"无接收记录";
    }
  }
  set("time-info","最近读取 "+tm(sys.clock).slice(0,8)+"　·　本机时间");
}
function renderDemo(){
  const d=sys.demo;
  show("demo-strip",!!d&&!archive&&!manualHidden);
  if(!d||archive||manualHidden)return;
  const scene=session.scenes[d.name], current=scene[d.index];
  const finished={done:"演示完成",stopped:"演示已结束",failed:"演示中断"};
  const computed=finished[d.phase]||(d.paused?"已暂停":current.title);
  set("step",String(d.index+1).padStart(2,"0")+" / "+String(scene.length).padStart(2,"0"));
  set("step-title",computed);
  set("step-explain",d.reason||(
    d.phase==="stopped"?"历史记录已保留，可继续手动操作。":
    d.paused?current.title+"。自动操作已暂停，通信仍保持。":
    d.phase==="checking"?"正在核对实际收包，请稍候…":
    d.phase==="ready"?"准备开始本轮实验。":current.description));
  $("demo-strip").classList.toggle("failed",d.phase==="failed");
  $("demo-progress").max=scene.length;
  $("demo-progress").value=d.index+(["hold","done"].includes(d.phase)?1:0);
  show("pause",inDemo());set("pause",d.paused?"继续":"暂停");
  set("stop",inDemo()?"结束":"收起");
}
function observerCard(o){
  const live=!archive&&sys.live.includes(o.who), e=o.last;
  const text=e?valueText[e.state]:o.window?"暂无状态":"未收到";
  const tag=e?badge(method(e),e.flag?"kept":"real"):"";
  return '<div class="monitor"><button class="observer" data-monitor="'+o.who+'" aria-pressed="'+(who===o.who&&kind==="receive")+
   '" aria-label="筛选监控端 '+o.who+' 的接收记录"><span class="avatar">'+o.who+'<i class="'+(live?"online":"")+'"></i></span>'+
   '<span><span class="monitor-state">'+esc(text)+tag+'</span><small id="age-'+o.who+'"></small></span>'+
   '<span class="received">'+o.received+' 条<small>'+(live?"监听中":"已离线")+'</small></span></button>'+
   (live?'<button type="button" class="icon" data-leave="'+o.who+'" title="退出监控端 '+o.who+'" aria-label="退出监控端 '+o.who+'">'+icon("leave")+'</button>':"")+'</div>';
}
function eventRow(e,i){
  const name=esc(session.kinds[e.kind]||e.kind);
  const node=e.who?"监控端 "+esc(e.who):e.kind==="publish"?esc(from[e.source]||"模拟排风扇"):"实验站";
  const status=e.state?valueText[e.state]:({subscribe:"订阅成功",window:"3 秒无消息",leave:"已退出",error:"操作异常"}[e.kind]||"—");
  const tag=method(e), type=tag==="—"?tag:badge(tag,e.kind==="receive"?e.flag?"kept":"real":"");
  return '<tr data-row="'+i+'"><td>'+clock(e.stamp)+'</td><td><span class="read-status event-'+e.kind+'">'+icon(typeIcon[e.kind])+
    name+'</span></td><td class="sender">'+node+'</td><td>'+esc(status)+'</td><td>'+type+'</td><td class="mono">'+flagText(e)+'</td><td>'+clock(e.reported_at)+
    '</td><td><button type="button" aria-label="查看事件 '+e.id+' 详情">详情</button></td></tr>';
}
function renderRuns(x){
  html("runs",x.runs.map(r=>'<tr data-run="'+r.id+'"><td><b class="mono">'+r.name+'</b> '+(r.id===x.active?badge("当前","kept"):"")+
    '</td><td class="mono">'+esc(full(r.started_at).slice(0,19))+'</td><td>'+esc(session.names[r.scenario])+
    '</td><td>'+r.published+'</td><td>'+r.received+'</td><td>'+r.observers+'</td><td><button>查看记录</button></td></tr>').join(""));
  pager("history-pager",x.more,runPages,x.runs.at(-1)?.id);
}
function pager(id,more,stack,tail){
  const list=$(id);list.replaceChildren();
  if(!more&&!stack.length)return;
  function link(title,act){
    const b=document.createElement("button");b.textContent=title;
    b.onclick=()=>{act();signature="";void refresh();};
    list.appendChild(b);
  }
  if(stack.length)link("上一页",()=>stack.pop());
  const mid=document.createElement("span");mid.className="small-text";mid.textContent="第 "+(stack.length+1)+" 页";list.appendChild(mid);
  if(more)link("下一页",()=>stack.push(tail));
}
function modal(title,content,button=null,confirm=null){
  set("modal-title",title);
  $("dialog-content").innerHTML=content;
  const actions=$("dialog-actions");actions.replaceChildren();
  if(button){
    const cancel=document.createElement("button");cancel.textContent="取消";cancel.className="btn normal";cancel.onclick=()=>$("dialog").close();
    const yes=document.createElement("button");yes.textContent=button;yes.className="btn primary";yes.onclick=()=>{$("dialog").close();confirm();};
    actions.append(cancel,yes);
  }
  $("dialog").showModal();
}
function fields(rows){
  return "<dl>"+rows.map(([a,b])=>"<dt>"+esc(a)+"</dt><dd>"+esc(b??"—")+"</dd>").join("")+"</dl>";
}
function details(e){
  const items=[["事件",session.kinds[e.kind]+"　#"+e.id],["实验主题",e.topic],["记录时间",full(e.stamp)]];
  if(e.who)items.push(["监控端",e.who],["客户端标识",e.client_id]);
  if(e.source)items.push(["设备来源",from[e.source]]);
  if(e.reported_at)items.push(["设备上报时间",full(e.reported_at)],["距上次上报",age(e.reported_at)]);
  if(e.qos!==null)items.push(["QoS",e.qos]);
  if(e.flag!==null)items.push(["RETAIN",flagText(e)+"　"+method(e)]);
  if(e.detail)items.push(["说明",e.detail]);
  let extra="";
  if(e.size!==null){
    items.push(["正文长度",e.size+" 字节"]);
    let raw=e.body;
    if(e.source) raw=JSON.stringify(JSON.parse(e.body),null,2);
    extra="<h3>消息正文</h3><pre>"+(e.size?esc(raw):"（零字节）")+"</pre>";
  }
  modal("事件详情",fields(items)+extra);
}
function chooseDemo(){
  const hints={cycle:"三个监控端依次加入，验证覆盖、空消息和清除后的实时交付。",ordinary:"先普通上报，再建立订阅，观察 3 秒后检查实时通信。",stale:"普通更新后再订阅，观察两端读数不一致，再修正保留值。"};
  const content='<p>演示会新建一轮实验，当前监控端将退出，已有记录会保留。每步都通过本机代理实际收发。</p>'+
    Object.entries(hints).map(([key,intro])=>'<button class="scene" data-scene="'+key+'"><b>'+esc(session.names[key])+'</b><small>'+intro+'</small>'+icon("right")+'</button>').join("");
  modal("选择演示流程",content);
}
function serviceInfo(){
  if(!session)return toast("无法取得本机服务状态。",true);
  modal("本机服务",fields([
    ["网页入口",location.origin],["消息代理","Mosquitto · 127.0.0.1:"+(sys?.port||session.port)],
    ["运行状态",sys?.broker?"代理进程运行中":"代理不可用"],["数据库","MySQL · 127.0.0.1:33316"],
    ["记录状态",frozen?"历史暂不可用":sys?.pending?sys.pending+" 条待写入":"可查询"],
    ["传输设置","MQTT 3.1.1 · QoS 1"],["当前订阅",sys?.live?.join("、")||"无"]])+
    "<h3>使用范围</h3><p>服务只监听本机回环地址。网页刷新只读数据，重新加入监控才会创建一条新的 MQTT 订阅。</p>");
}
function showHelp(){
  modal("实验台使用说明",'<h3>手动对照</h3><p>开启「保留发布」，上报开启，再加入监控端 A。A 收到补发的「开」。上报关闭并加入 B，比较 A 的实时转发与 B 的订阅补发。</p>'+
    '<h3>清除与关闭</h3><p>清除发送零字节保留消息。已有订阅可收到一条空消息，新订阅没有旧值可收。清除不等于风扇关机。</p>'+
    '<h3>读懂接收记录</h3><p>点一个监控端筛选它的收包，再打开事件详情。MQTT 3.1.1 下接收标志 1 表示订阅补发，0 表示实时转发。上报时间早于接收时间，可能包含等待订阅的时间。</p>'+
    '<h3>状态可信度</h3><p>发布端图示展示上次操作。最近保留值来自本轮的发布确认，代理重启后不保证仍有保留值。超过 1 分钟的补发消息会提示核实，时间短也不能证明设备在线。</p>'+
    '<h3>演示与离线使用</h3><p>流程演示会新建实验，支持暂停和结束。新建或退出监控不会删除历史。中断的连接需要重新加入。启动后无需访问外部网络。</p>');
}
listen("new",()=>modal("新建独立实验","<p>新实验使用独立主题，当前监控端将停止监听。你可以在历史记录中回查本轮数据。</p>","新建实验",()=>post("new")));
listen("demo",chooseDemo);
listen("on",()=>post("publish",{state:"ON",retain:$("retain").checked}));
listen("off",()=>post("publish",{state:"OFF",retain:$("retain").checked}));
listen("join",()=>post("join"));
listen("clear",()=>modal("清除本轮保留值","<p>代理会移除当前主题的保留值，并向已有监控端发送一条空消息。历史记录仍可查询。</p>","确认清除",()=>post("clear")));
listen("pause",()=>post("pause"));
listen("stop",()=>{if(inDemo())void post("stop");else{manualHidden=true;show("demo-strip",false);}});
listen("help",showHelp);listen("health",serviceInfo);
function presentationMode(on) {
  document.body.classList.toggle("projector",on);
  $("present").setAttribute("aria-pressed",String(on));
  set("present-name",on?"退出投屏":"投屏");
}
listen("present",async()=>{
  const on=!document.body.classList.contains("projector");
  presentationMode(on);
  try{
    if(on&&document.fullscreenEnabled)await document.documentElement.requestFullscreen();
    else if(!on&&document.fullscreenElement)await document.exitFullscreen();
  }catch{toast("已切换紧凑版式。浏览器不允许全屏时可按 F11。");}
});
document.addEventListener("fullscreenchange",()=>{if(!document.fullscreenElement)presentationMode(false);});
listen("refresh",()=>{pageStack=[];signature="";void refresh();});
listen("refresh-runs",()=>{runPages=[];void refresh();});
listen("close",()=>$("dialog").close());
listen("dialog-content",e=>{
  const b=e.target.closest("[data-scene]");
  if(b){$("dialog").close();void post("new",{scenario:b.dataset.scene});}
});
listen("copy",async()=>{
  if(!state)return;
  try{await navigator.clipboard.writeText(state.topic);toast("已复制本轮主题。");}
  catch{modal("实验主题","<pre>"+esc(state.topic)+"</pre>");}
});
listen("events",e=>{const row=e.target.closest("[data-row]");if(row&&state)details(state.events[Number(row.dataset.row)]);});
listen("runs",e=>{const row=e.target.closest("[data-run]");if(row)location.hash="history/"+row.dataset.run;});
listen("filters",e=>{
  const btn=e.target.closest("[data-kind]");
  if(btn){kind=btn.dataset.kind;if(kind==="publish")who="";pageStack=[];updateFilters();void refresh();}
});
$("observer-filter").onchange=e=>{
  who=e.target.value;if(who&&kind==="publish")kind="receive";pageStack=[];updateFilters();void refresh();
};
listen("watch-list",e=>{
  const leave=e.target.closest("[data-leave]"), monitor=e.target.closest("[data-monitor]");
  if(leave){void post("leave",{who:leave.dataset.leave});return;}
  if(monitor){
    if(who===monitor.dataset.monitor&&kind==="receive")resetFilters();
    else{who=monitor.dataset.monitor;kind="receive";pageStack=[];}
    updateFilters(); void refresh();
    if(window.innerWidth<950)$("records").scrollIntoView({block:"start"});
  }
});
function route(){
  const match=location.hash.match(/^#history\/([1-9]\d{0,16})$/);
  historyOnly=location.hash==="#history";archive=match?Number(match[1]):null;
  resetFilters();state=null;frozen=true;manualHidden=false;
  show("history",historyOnly);show("experiment",!historyOnly);
  show("archive-actions",!!archive);show("actions",!archive);
  show("archive-note",!!archive);set("archive-note",archive?"正在查看 "+runName(archive)+" 的历史快照，操作已禁用。":"");
  show("demo-strip",false);show("insight",false);show("empty",false);
  for(const id of ["events","watch-list"])html(id,"");
  $("pager").replaceChildren();
  set("topic","正在读取实验…");set("run-name","连接中");
  set("device-value","读取中");set("retained-value","读取中");set("reported","");set("retained-note","");
  $("fan-art").classList.remove("spinning");
  for(const id of ["n-publish","n-receive","watch-count"])set(id,"—");
  if(!archive&&!historyOnly)runPages=[];
  for(const id of ["nav-live","nav-history"])$(id).removeAttribute("aria-current");
  $(historyOnly||archive?"nav-history":"nav-live").setAttribute("aria-current","page");
  document.title=(historyOnly?"历史记录":archive?"实验 "+runName(archive):"保留消息实验台")+" · MQTT 实验站";
  window.scrollTo(0,0);enabled();void refresh();
}
window.addEventListener("hashchange",route);
document.addEventListener("visibilitychange",()=>{if(!document.hidden)void refresh();});
route();
async function poll(){
  if(!document.hidden&&!busy&&!loading&&!historyOnly&&!archive)await refresh();
  else if(frozen&&!loading&&!document.hidden)await refresh();
  setTimeout(poll,inDemo()?450:(sys?.live?.length?1200:3500));
}
setTimeout(poll,1300);
