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
  function hhmm(min){ if(min==null) return ""; min=((min%1440)+1440)%1440; var h=Math.floor(min/60),m=min%60,ap=h<12?"a":"p",hh=(h%12)||12; return hh+(m?":"+("0"+m).slice(-2):"")+ap; }
  function fmtDay(ds){ var p=ds.split("-"); var dt=new Date(p[0],p[1]-1,p[2],12); return dt.toLocaleDateString(undefined,{weekday:"short",month:"short",day:"numeric"}); }
  // epoch <-> <input type=datetime-local> (device local time = shop time)
  function p2(n){return ("0"+n).slice(-2);}
  function toLocalInput(sec){ if(!sec) return ""; var d=new Date(sec*1000); return d.getFullYear()+"-"+p2(d.getMonth()+1)+"-"+p2(d.getDate())+"T"+p2(d.getHours())+":"+p2(d.getMinutes()); }
  function fromLocalInput(v){ if(!v) return null; var t=new Date(v).getTime(); return isNaN(t)?null:Math.floor(t/1000); }
  function minToInput(m){ if(m==null) return ""; m=((m%1440)+1440)%1440; return p2(Math.floor(m/60))+":"+p2(m%60); }
  function toast(m){ var t=document.getElementById("toast"); if(!t){ t=document.createElement("div"); t.id="toast"; t.style.cssText="position:fixed;left:50%;bottom:86px;transform:translateX(-50%);background:#2a241d;border:1px solid #4a4034;color:#f4efe7;padding:10px 16px;border-radius:12px;font-size:14px;z-index:50;opacity:0;transition:opacity .2s"; document.body.appendChild(t); } t.textContent=m; t.style.opacity="1"; setTimeout(function(){t.style.opacity="0";},2200); }
  function qid(){ var m=location.search.match(/[?&]id=(\d+)/); return m?m[1]:""; }

  async function api(path,opts){
    opts=opts||{}; opts.credentials="same-origin";
    opts.headers=Object.assign({"Content-Type":"application/json"},opts.headers||{});
    try{ var r=await fetch(path,opts); return await r.json(); }catch(e){ return {ok:false,error:"network"}; }
  }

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

    // ---- Gusto YTD / pay ----
    h+='<div class="card"><h2>Pay</h2>';
    h+=kv("Rate", money(d.rate)+"/hr");
    h+=kv("Overtime rate", d.ot_rate!=null?(money(d.ot_rate)+"/hr"):("same as base (after "+(d.ot_threshold||40)+"h)"));
    h+=kv("This week (hours × rate)", money(d.week_pay));
    if(d.gusto){
      var gg=d.gusto;
      h+='<div class="ghdr">From Gusto'+(gg.updated?' · synced '+dayName(gg.updated):'')+'</div>';
      h+=kv("YTD gross", money(gg.ytd_gross));
      h+=kv("YTD take-home (net)", money(gg.ytd_net));
      if(gg.ytd_tips) h+=kv("YTD tips", money(gg.ytd_tips));
      if(gg.ytd_taxes) h+=kv("YTD taxes withheld", money(gg.ytd_taxes));
      if(gg.last_check_net||gg.last_check_gross){
        h+='<div class="ghdr">Last paycheck'+(gg.last_check_date?' · '+esc(gg.last_check_date):'')+'</div>';
        h+=kv("Net", money(gg.last_check_net));
        if(gg.last_check_gross) h+=kv("Gross", money(gg.last_check_gross));
        if(gg.last_check_tips) h+=kv("Tips", money(gg.last_check_tips));
      }
    } else {
      h+='<div class="note">YTD pay, net and tips appear here once Gusto syncs (runs daily from payroll).</div>';
    }
    h+='</div>';

    h+=kv("Email", d.email?esc(d.email):'<span style="color:#8a8072">none set</span>', true);

    // ---- Schedule (editable) ----
    h+='<div class="card"><div class="chdr"><h2>Upcoming shifts</h2><button class="addlink" id="addShift">+ Add shift</button></div>';
    h+='<div id="shiftWrap">';
    if(!d.shifts||!d.shifts.length) h+='<div class="empty">No upcoming shifts scheduled.</div>';
    else d.shifts.forEach(function(s){ h+=shiftRow(s); });
    h+='</div></div>';

    // ---- Clock-ins (editable) ----
    h+='<div class="card"><div class="chdr"><h2>Clock-ins</h2><button class="addlink" id="addPunch">+ Add missed punch</button></div>';
    h+='<div id="punchWrap">';
    if(!d.punches||!d.punches.length) h+='<div class="empty">No clock-ins yet.</div>';
    else d.punches.forEach(function(p){ h+=punchRow(p); });
    h+='</div></div>';

    root.innerHTML=h;
    document.getElementById("editBtn").onclick=function(){ renderEdit(DATA); };
    document.getElementById("addShift").onclick=function(){ openShiftEditor(null); };
    document.getElementById("addPunch").onclick=function(){ openPunchEditor(null); };
    wireRows();
    smartBack();
  }

  // ---------- punches ----------
  function punchRow(p){
    var right = p.open ? '<b style="color:#58c27d">in now</b> · '+ago(p.in) : '<b>'+p.hours.toFixed(2)+'h</b>';
    return '<div class="prow tap" data-punch="'+p.id+'"><div class="d">'+esc(dayName(p.in))+
      (p.source==="kiosk-offline"?'<span class="chip on">synced</span>':'')+
      (p.edited?'<span class="chip ed">edited</span>':'')+
      '<small>'+clock(p.in)+' → '+(p.out?clock(p.out):'—')+'</small></div>'+
      '<div class="t">'+right+' <span class="chev">›</span></div></div>';
  }
  function openPunchEditor(p){
    var isNew=!p;
    var h='<div class="editor"><h3>'+(isNew?"Add a missed punch":"Edit clock-in")+'</h3>';
    h+=field("Clock in",'<input id="e_in" type="datetime-local" value="'+(p?toLocalInput(p.in):toLocalInput(Math.floor(Date.now()/1000)))+'">');
    h+=field("Clock out <span class=\'hint\'>(leave blank = still on the clock)</span>",'<input id="e_out" type="datetime-local" value="'+(p&&p.out?toLocalInput(p.out):"")+'">');
    h+='<div class="btnrow"><button class="btn primary" id="pSave">Save</button><button class="btn ghost" id="pCancel">Cancel</button></div>';
    if(!isNew) h+='<button class="btn danger" id="pDel">Delete this punch</button>';
    h+='</div>';
    openModal(h);
    document.getElementById("pCancel").onclick=closeModal;
    document.getElementById("pSave").onclick=async function(){
      var ci=fromLocalInput(document.getElementById("e_in").value);
      var co=fromLocalInput(document.getElementById("e_out").value);
      if(!ci){ toast("Pick a clock-in time"); return; }
      if(co&&co<ci){ toast("Clock-out is before clock-in"); return; }
      var body=isNew?{emp_id:DATA.id,clock_in:ci,clock_out:co}:{id:p.id,clock_in:ci,clock_out:co};
      var r=await api("/api/admin/punch",{method:"POST",body:JSON.stringify(body)});
      if(r&&r.ok){ closeModal(); toast(isNew?"Punch added":"Punch updated"); await load(); }
      else toast((r&&r.error)||"Error");
    };
    if(!isNew) document.getElementById("pDel").onclick=arm(function(){
      return api("/api/admin/punch/"+p.id,{method:"DELETE"}).then(function(r){
        if(r&&r.ok){ closeModal(); toast("Deleted"); return load(); } else toast((r&&r.error)||"Error");
      });
    },"pDel","Delete this punch");
  }

  // ---------- shifts ----------
  var AREAS=["Kitchen","Front","Grill","Prep","Cashier","Delivery"];
  function shiftRow(s){
    return '<div class="prow tap" data-shift="'+s.id+'"><div class="d">'+esc(fmtDay(s.day))+
      '<small>'+(s.area?esc(s.area):"")+(s.note?" · "+esc(s.note):"")+'</small></div>'+
      '<div class="t"><b>'+hhmm(s.start)+' – '+hhmm(s.end)+'</b> <span class="chev">›</span></div></div>';
  }
  function openShiftEditor(s){
    var isNew=!s;
    function todayISO(){var d=new Date();return d.getFullYear()+"-"+p2(d.getMonth()+1)+"-"+p2(d.getDate());}
    var h='<div class="editor"><h3>'+(isNew?"Add a shift":"Edit shift")+'</h3>';
    h+=field("Day",'<input id="s_day" type="date" value="'+(s?s.day:todayISO())+'">');
    var opts=AREAS.map(function(a){var sel=(s&&s.area===a)?" selected":"";return '<option'+sel+'>'+a+'</option>';}).join("");
    if(s&&AREAS.indexOf(s.area)<0&&s.area) opts='<option selected>'+esc(s.area)+'</option>'+opts;
    h+=field("Area",'<select id="s_area">'+opts+'</select>');
    h+='<div class="frow">'+
       field("Start",'<input id="s_start" type="time" value="'+(s?minToInput(s.start):"11:00")+'">')+
       field("End",'<input id="s_end" type="time" value="'+(s?minToInput(s.end):"19:00")+'">')+
       '</div>';
    h+=field("Note <span class=\'hint\'>(optional)</span>",'<input id="s_note" type="text" value="'+(s?esc(s.note||""):"")+'" placeholder="e.g. opening, double">');
    h+='<div class="btnrow"><button class="btn primary" id="sSave">Save</button><button class="btn ghost" id="sCancel">Cancel</button></div>';
    if(!isNew) h+='<button class="btn danger" id="sDel">Delete this shift</button>';
    h+='</div>';
    openModal(h);
    document.getElementById("sCancel").onclick=closeModal;
    document.getElementById("sSave").onclick=async function(){
      var body={emp_id:DATA.id,day:document.getElementById("s_day").value,
        area:document.getElementById("s_area").value,
        start:document.getElementById("s_start").value,end:document.getElementById("s_end").value,
        note:document.getElementById("s_note").value.trim()};
      if(!isNew) body.id=s.id;
      if(!body.day||!body.start||!body.end){ toast("Pick a day and times"); return; }
      var r=await api("/api/sched/shift",{method:"POST",body:JSON.stringify(body)});
      if(r&&r.ok){ closeModal(); toast(isNew?"Shift added":"Shift updated"); await load(); }
      else toast((r&&r.error)||"Error");
    };
    if(!isNew) document.getElementById("sDel").onclick=arm(function(){
      return api("/api/sched/shift/"+s.id,{method:"DELETE"}).then(function(r){
        if(r&&r.ok){ closeModal(); toast("Deleted"); return load(); } else toast((r&&r.error)||"Error");
      });
    },"sDel","Delete this shift");
  }

  function wireRows(){
    Array.prototype.forEach.call(document.querySelectorAll("[data-punch]"),function(el){
      el.onclick=function(){ var p=(DATA.punches||[]).filter(function(x){return String(x.id)===el.getAttribute("data-punch");})[0]; if(p) openPunchEditor(p); };
    });
    Array.prototype.forEach.call(document.querySelectorAll("[data-shift]"),function(el){
      el.onclick=function(){ var s=(DATA.shifts||[]).filter(function(x){return String(x.id)===el.getAttribute("data-shift");})[0]; if(s) openShiftEditor(s); };
    });
  }

  // ---------- profile edit (name/pin/pay/rate/email/active) ----------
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
    document.getElementById("saveBtn").onclick=saveProfile;
    document.getElementById("rmBtn").onclick=arm(function(){
      return api("/api/admin/employees/"+d.id,{method:"DELETE"}).then(function(r){
        if(r&&r.ok){ toast("Removed"); location.href="/admin#team"; } else toast((r&&r.error)||"Error");
      });
    },"rmBtn","Remove employee");
    smartBack();
  }
  async function saveProfile(){
    var btn=document.getElementById("saveBtn"); btn.disabled=true;
    var body={ id:DATA.id,
      name:(document.getElementById("f_name").value.trim()||DATA.name),
      pin:document.getElementById("f_pin").value.trim(),
      pay_type:document.getElementById("f_pt").value,
      rate:document.getElementById("f_rate").value,
      ot_rate:document.getElementById("f_ot").value===""?null:document.getElementById("f_ot").value,
      ot_threshold:document.getElementById("f_thr").value,
      email:document.getElementById("f_email").value.trim(),
      active:document.getElementById("f_active").checked?1:0 };
    if(!body.pin){ btn.disabled=false; toast("PIN can't be blank"); return; }
    var r=await api("/api/admin/employees",{method:"POST",body:JSON.stringify(body)});
    if(r&&r.ok){ toast("Saved"); await load(); }
    else { btn.disabled=false; toast((r&&r.error)||"Error saving"); }
  }

  // ---------- modal + helpers ----------
  function openModal(inner){
    var m=document.getElementById("modal");
    if(!m){ m=document.createElement("div"); m.id="modal"; m.className="modal"; document.body.appendChild(m); }
    m.innerHTML='<div class="sheet">'+inner+'</div>';
    m.style.display="flex";
    m.onclick=function(ev){ if(ev.target===m) closeModal(); };
  }
  function closeModal(){ var m=document.getElementById("modal"); if(m){ m.style.display="none"; m.innerHTML=""; } }
  function arm(action,id,label){
    var armed=false;
    return function(){ var b=document.getElementById(id);
      if(!armed){ armed=true; b.textContent="Tap again to confirm"; setTimeout(function(){armed=false;if(b)b.textContent=label;},3000); return; }
      b.disabled=true; action();
    };
  }
  function smartBack(){
    var b=document.getElementById("back"); if(!b) return;
    b.onclick=function(ev){ if(document.referrer && document.referrer.indexOf(location.host)!==-1){ ev.preventDefault(); history.back(); } };
  }
  function tile(n,l){ return '<div class="tile"><div class="n">'+n+'</div><div class="l">'+l+'</div></div>'; }
  function kv(k,v,card){ var row='<div class="kv"><span class="k">'+k+'</span><span class="v">'+v+'</span></div>'; return card?('<div class="card">'+row+'</div>'):row; }
  function field(lab,input){ return '<div class="fld"><label>'+lab+'</label>'+input+'</div>'; }

  load();
})();
