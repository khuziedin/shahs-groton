(function () {
  var root = document.getElementById("root");
  var DATA = null;
  function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,function(c){return({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c];});}
  function money(n){return "$"+(Math.round((n||0)*100)/100).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});}
  function clock(sec){return new Date(sec*1000).toLocaleTimeString([],{hour:"numeric",minute:"2-digit"});}
  function dayName(sec){return new Date(sec*1000).toLocaleDateString(undefined,{weekday:"short",month:"short",day:"numeric"});}
  function ago(sec){var s=Math.max(0,Math.floor(Date.now()/1000)-sec),h=Math.floor(s/3600),m=Math.floor((s%3600)/60);return h?(h+"h "+m+"m"):(m+"m");}
  function initials(n){var p=String(n||"").trim().split(/\s+/);return ((p[0]||"")[0]||"").toUpperCase()+((p[1]||"")[0]||"").toUpperCase();}
  var AVC=["#8a5a2b","#2f6d4f","#6d4a8a","#8a2f4a","#2f5d8a","#8a7a2f","#4a6d2f"];
  function avatar(d){
    if(d.photo) return '<img class="av" src="/data/photos/'+encodeURIComponent(d.photo)+'" alt="">';
    var c=AVC[(String(d.name||"").length)%AVC.length];
    return '<div class="av" style="background:'+c+'">'+esc(initials(d.name))+'</div>';
  }
  function hhmm(min){ if(min==null) return ""; var h=Math.floor(min/60),m=min%60,ap=h<12?"a":"p",hh=(h%12)||12; return hh+(m?":"+("0"+m).slice(-2):"")+ap; }
  function fmtDay(ds){ var p=ds.split("-"); var dt=new Date(p[0],p[1]-1,p[2],12); return dt.toLocaleDateString(undefined,{weekday:"short",month:"short",day:"numeric"}); }
  function toast(m){ var t=document.getElementById("toast"); if(!t){ t=document.createElement("div"); t.id="toast"; t.style.cssText="position:fixed;left:50%;bottom:86px;transform:translateX(-50%);background:#2a241d;border:1px solid #4a4034;color:#f4efe7;padding:10px 16px;border-radius:12px;font-size:14px;z-index:50;opacity:0;transition:opacity .2s"; document.body.appendChild(t); } t.textContent=m; t.style.opacity="1"; setTimeout(function(){t.style.opacity="0";},2200); }
  function qid(){ var m=location.search.match(/[?&]id=(\d+)/); return m?m[1]:""; }

  async function load(){
    var id=qid();
    if(!id){ root.innerHTML='<div class="empty">No employee selected.</div>'; return; }
    var r;
    try{ r=await fetch("/api/employee/"+id,{credentials:"same-origin"}); }
    catch(e){ root.innerHTML='<div class="loading">Network error.</div>'; return; }
    if(r.status===401){ location.href="/owner/login"; return; }
    if(r.status===404){ root.innerHTML='<div class="empty">Employee not found.</div>'; return; }
    if(!r.ok){ root.innerHTML='<div class="loading">Couldn\'t load.</div>'; return; }
    DATA=await r.json(); renderView(DATA);
  }

  function renderView(d){
    document.getElementById("ttl").textContent=d.name;
    var h="";
    h+='<div class="card"><div class="pro">'+avatar(d)+
      '<div class="nm"><b>'+esc(d.name)+'</b>'+
      '<div class="sub">'+(d.pay_type==="cash"?"Cash pay":"Check pay")+(d.active?"":" · inactive")+'</div>'+
      (d.on_clock
        ? '<span class="badge on">● On the clock · '+ago(d.since)+'</span>'
        : '<span class="badge off">Off the clock</span>')+
      '</div>'+
      '<button class="editbtn2" id="editBtn">Edit</button>'+
      '</div></div>';

    h+='<div class="tiles">'+
      tile((d.hours.today||0).toFixed(1)+"h","Today")+
      tile((d.hours.week||0).toFixed(1)+"h","This week")+
      tile((d.hours.last_week||0).toFixed(1)+"h","Last week")+
      '</div>';

    h+='<div class="card"><h2>Pay &amp; contact</h2>';
    h+=kv("Pay type", d.pay_type==="cash"?"Cash":"Check (Gusto)");
    h+=kv("Rate", money(d.rate)+"/hr");
    h+=kv("Overtime rate", d.ot_rate!=null?(money(d.ot_rate)+"/hr"):("same as base (after "+(d.ot_threshold||40)+"h)"));
    h+=kv("This week's pay (so far)", money(d.week_pay));
    h+=kv("Email", d.email?esc(d.email):'<span style="color:#8a8072">none set</span>');
    h+='</div>';

    h+='<div class="card"><h2>Upcoming shifts</h2>';
    if(!d.shifts||!d.shifts.length) h+='<div class="empty">No upcoming shifts scheduled.</div>';
    else d.shifts.forEach(function(s){
      h+='<div class="prow"><div class="d">'+esc(fmtDay(s.day))+
        '<small>'+(s.area?esc(s.area):"")+(s.note?" · "+esc(s.note):"")+'</small></div>'+
        '<div class="t"><b>'+hhmm(s.start)+' – '+hhmm(s.end)+'</b></div></div>';
    });
    h+='</div>';

    h+='<div class="card"><h2>Recent clock-ins</h2>';
    if(!d.punches||!d.punches.length) h+='<div class="empty">No clock-ins yet.</div>';
    else d.punches.forEach(function(p){
      var right = p.open ? '<b style="color:#58c27d">in now</b> · '+ago(p.in) : '<b>'+p.hours.toFixed(2)+'h</b>';
      h+='<div class="prow"><div class="d">'+esc(dayName(p.in))+
        (p.source==="kiosk-offline"?'<span class="chip on">synced</span>':'')+
        '<small>'+clock(p.in)+' → '+(p.out?clock(p.out):'—')+'</small></div>'+
        '<div class="t">'+right+'</div></div>';
    });
    h+='</div>';

    root.innerHTML=h;
    document.getElementById("editBtn").onclick=function(){ renderEdit(DATA); };
    smartBack();
  }

  function renderEdit(d){
    document.getElementById("ttl").textContent="Edit "+d.name;
    var h='<div class="card"><h2>Edit employee</h2>';
    h+=field("Name",'<input id="f_name" type="text" value="'+esc(d.name)+'">');
    h+=field("Clock-in PIN",'<input id="f_pin" type="text" inputmode="numeric" maxlength="6" value="'+esc(d.pin||"")+'">');
    h+=field("Pay type",
      '<select id="f_pt"><option value="check"'+(d.pay_type!=="cash"?" selected":"")+'>Check (Gusto)</option>'+
      '<option value="cash"'+(d.pay_type==="cash"?" selected":"")+'>Cash</option></select>');
    h+=field("Rate $/hr",'<input id="f_rate" type="number" step="0.01" value="'+(d.rate!=null?d.rate:"")+'">');
    h+=field("Overtime rate $/hr <span class=\'hint\'>(blank = same as base)</span>",'<input id="f_ot" type="number" step="0.01" value="'+(d.ot_rate!=null?d.ot_rate:"")+'" placeholder="same as base">');
    h+=field("Overtime after (hours/week)",'<input id="f_thr" type="number" step="1" value="'+(d.ot_threshold!=null?d.ot_threshold:40)+'">');
    h+=field("Email <span class=\'hint\'>(for their weekly pay stub)</span>",'<input id="f_email" type="email" value="'+esc(d.email||"")+'" placeholder="employee@email.com">');
    h+='<label class="chkrow"><input type="checkbox" id="f_active"'+(d.active?" checked":"")+'> <span>Active (uncheck to hide from the kiosk &amp; reports)</span></label>';
    h+='<div class="btnrow"><button class="btn primary" id="saveBtn">Save changes</button>'+
       '<button class="btn ghost" id="cancelBtn">Cancel</button></div>';
    h+='<button class="btn danger" id="rmBtn">Remove employee</button>';
    h+='</div>';
    root.innerHTML=h;

    document.getElementById("cancelBtn").onclick=function(){ renderView(DATA); };
    document.getElementById("saveBtn").onclick=save;
    var rm=document.getElementById("rmBtn"), armed=false;
    rm.onclick=async function(){
      if(!armed){ armed=true; rm.textContent="Tap again to remove"; setTimeout(function(){armed=false;rm.textContent="Remove employee";},3000); return; }
      rm.disabled=true;
      var r=await api("/api/admin/employees/"+d.id,{method:"DELETE"});
      if(r&&r.ok){ toast("Removed"); location.href="/admin#team"; } else { rm.disabled=false; toast((r&&r.error)||"Error"); }
    };
    smartBack();
  }

  async function save(){
    var btn=document.getElementById("saveBtn"); btn.disabled=true;
    var body={
      id:DATA.id,
      name:(document.getElementById("f_name").value.trim()||DATA.name),
      pin:document.getElementById("f_pin").value.trim(),
      pay_type:document.getElementById("f_pt").value,
      rate:document.getElementById("f_rate").value,
      ot_rate:document.getElementById("f_ot").value===""?null:document.getElementById("f_ot").value,
      ot_threshold:document.getElementById("f_thr").value,
      email:document.getElementById("f_email").value.trim(),
      active:document.getElementById("f_active").checked?1:0
    };
    if(!body.pin){ btn.disabled=false; toast("PIN can't be blank"); return; }
    var r=await api("/api/admin/employees",{method:"POST",body:JSON.stringify(body)});
    if(r&&r.ok){ toast("Saved"); await load(); }
    else { btn.disabled=false; toast((r&&r.error)||"Error saving"); }
  }

  async function api(path,opts){
    opts=opts||{}; opts.credentials="same-origin";
    opts.headers=Object.assign({"Content-Type":"application/json"},opts.headers||{});
    try{ var r=await fetch(path,opts); return await r.json(); }catch(e){ return {ok:false,error:"network"}; }
  }

  function smartBack(){
    var b=document.getElementById("back");
    b.onclick=function(ev){
      if(document.referrer && document.referrer.indexOf(location.host)!==-1){ ev.preventDefault(); history.back(); }
    };
  }
  function tile(n,l){ return '<div class="tile"><div class="n">'+n+'</div><div class="l">'+l+'</div></div>'; }
  function kv(k,v){ return '<div class="kv"><span class="k">'+k+'</span><span class="v">'+v+'</span></div>'; }
  function field(lab,input){ return '<div class="fld"><label>'+lab+'</label>'+input+'</div>'; }

  load();
})();
