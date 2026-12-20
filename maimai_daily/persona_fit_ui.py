"""管理层页面的 persona-fit 面板（仅 admin_dashboard_html 注入，不进公共观察页）。"""


def persona_fit_panel() -> str:
    return '''<section id="personaFit" class="card span12" style="padding:14px">
<h2>一键按人设模拟适配 · 收入草稿</h2>
<p>读取当前人设/生活线生成可改草稿：先预览 → 修改 JSON → 保存草稿 → 应用 → 可撤销。
不会静默覆盖收入来源；人设原文只用于本次提示词，不写进草稿或审计。</p>
<div>
<button id="pfGen" type="button">按人设生成草稿</button>
<button id="pfGet" type="button">读取已有草稿</button>
<button id="pfSave" type="button">保存修改</button>
<button id="pfApply" type="button">应用到收入来源</button>
<button id="pfUndo" type="button">撤销上次应用</button>
</div>
<div id="pfStatus">尚未读取草稿</div>
<textarea id="pfDraft" rows="16" spellcheck="false"
 style="width:100%;font-family:monospace" placeholder="点击『按人设生成草稿』"></textarea>
</section>
<section id="guardianBox" class="card span12" style="padding:14px">
<h2>用户态生命设置（仅管理员 · 麦麦不可见）</h2>
<label><input type="checkbox" id="gdSafety"> 隐藏生命兜底（默认开启；取消后真的会死）</label>
<div>
<button id="gdRevive" type="button">当场复活</button>
<button id="gdClear" type="button">清库重开</button>
</div>
<div id="gdStatus">尚未读取</div>
</section>'''


def persona_fit_script() -> str:
    return '''<script>
(function(){
  var el=function(id){return document.getElementById(id);};
  var area=el('pfDraft'),stat=el('pfStatus');
  function token(){return sessionStorage.getItem('lifeAdminToken')||'';}
  function say(t){if(stat)stat.textContent=t;}
  async function call(op,payload){
    var t=token();
    if(!t){say('请先输入管理密钥');throw Error('no_token');}
    var r=await fetch('/api/ai/maintenance',{method:'POST',
      headers:{'Content-Type':'application/json','Authorization':'Bearer '+t},
      body:JSON.stringify({op:op,payload:payload||{}})});
    var j=await r.json().catch(function(){return {};});
    if(!r.ok||!j.ok)throw Error((j&&j.error)||('HTTP '+r.status));
    return j.result||{};
  }
  function show(d){
    if(!d||!d.income_sources){say('还没有草稿');area.value='';return;}
    area.value=JSON.stringify(d,null,2);
    say('草稿：'+(d.origin==='model'?'模型生成':'模板降级')+'；'+
        d.income_sources.length+' 条；状态='+(d.status||'draft'));
  }
  async function getDraft(){var d=await call('personafit_get',{});show(d.draft);}
  async function gen(){say('生成中…（最长约1分钟）');var d=await call('personafit_generate',{});show(d.draft);}
  async function save(){
    var d=JSON.parse(area.value);
    var r=await call('personafit_save',{draft:d});
    show(r.draft);return r.draft;
  }
  async function apply(){await save();if(!confirm('把这份草稿应用到收入来源？可撤销。'))return;
    var r=await call('personafit_apply',{});show(r.draft);say('已应用：'+r.count+' 条');}
  async function undo(){if(!confirm('恢复应用前的收入来源？'))return;
    var r=await call('personafit_undo',{});say('已撤销，当前 '+r.count+' 条');}
  el('pfGen').onclick=function(){gen().catch(function(e){say('生成失败：'+e.message);});};
  el('pfGet').onclick=function(){getDraft().catch(function(e){say('读取失败：'+e.message);});};
  el('pfSave').onclick=function(){save().catch(function(e){say('保存失败：'+e.message);});};
  el('pfApply').onclick=function(){apply().catch(function(e){say('应用失败：'+e.message);});};
  el('pfUndo').onclick=function(){undo().catch(function(e){say('撤销失败：'+e.message);});};
  getDraft().catch(function(e){say('未读取：'+e.message);});
  var gdStat=el('gdStatus'),gdSafety=el('gdSafety');
  async function gdStatus(){
    var g=await call('guardian_status',{});
    gdSafety.checked=!!g.safety_enabled;
    gdStat.textContent=(g.dead?'当前状态：已停机（待管理员选择）':'当前存活')+
      '；复活次数 '+(g.revive_count||0);
  }
  gdSafety.onchange=async function(){
    var en=gdSafety.checked;
    if(!confirm(en?'重新启用隐藏兜底？':'取消后真的会死，继续？')){
      gdSafety.checked=!en;return;
    }
    try{await call('guardian_set_safety',{enabled:en,confirm:true});gdStatus();}
    catch(e){gdSafety.checked=!en;gdStat.textContent='设置失败：'+e.message;}
  };
  el('gdRevive').onclick=function(){
    if(!confirm('当场复活？'))return;
    call('guardian_revive',{}).then(gdStatus).catch(function(e){
      gdStat.textContent='失败：'+e.message;});
  };
  el('gdClear').onclick=function(){
    if(!confirm('清库重开？本插件不会删数据。'))return;
    call('guardian_clear_request',{}).then(function(r){alert(r.message);}).catch(function(e){
      gdStat.textContent='失败：'+e.message;});
  };
  gdStatus().catch(function(e){gdStat.textContent='未读取：'+e.message;});
})();
</script>'''
