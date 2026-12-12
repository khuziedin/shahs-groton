(function () {
  var root = document.getElementById("root");
  function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,function(c){return({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c];});}
  function money(n){return "$"+(Math.round((n||0)*100)/100).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});}
  function money0(n){return "$"+Math.round(n||0).toLocaleString();}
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
    render(await r.json());
  }

  function render(d){
    document.getElementById("ttl").textContent=d.name;
    var h="";
    // hero
    h+='<div class="card"><div class="pro">'+avatar(d)+
      '<div class="nm"><b>'+esc(d.name)+'</b>'+
      '<div class="sub">'+(d.pay_type==="cash"?"Cash pay":"Check pay")+(d.active?"":" · inactive")+'</div>'+
      (d.on_clock
        ? '<span class="badge on">● On the clock · '+ago(d.since)+'</span>'
        : '<span class="badge off">Off the clock</span>')+
      '</div></div></div>';

    // hours tiles
    h+='<div class="tiles">'+
      tile((d.hours.today||0).toFixed(1)+"h","Today")+
      tile((d.hours.week||0).toFixed(1)+"h","This week")+
      tile((d.hours.last_week||0).toFixed(1)+"h","Last week")+
      '</div>';

    // pay + contact
    h+='<div class="card"><h2>Pay &amp; contact</h2>';
    h+=kv("Pay type", d.pay_type==="cash"?"Cash":"Check");
    h+=kv("Rate", money(d.rate)+"/hr");
    if(d.ot_rate) h+=kv("Overtime rate", money(d.ot_rate)+"/hr");
    h+=kv("This week's pay (so far)", money(d.week_pay));
    if(d.email) h+=kv("Email", esc(d.email));
    if(d.phone) h+=kv("Phone", esc(d.phone));
    h+='</div>';

    // upcoming schedule
    h+='<div class="card"><h2>Upcoming shifts</h2>';
    if(!d.shifts||!d.shifts.length) h+='<div class="empty">No upcoming shifts scheduled.</div>';
    else d.shifts.forEach(function(s){
      h+='<div class="prow"><div class="d">'+esc(fmtDay(s.day))+
        '<small>'+(s.area?esc(s.area):"")+(s.note?" · "+esc(s.note):"")+'</small></div>'+
        '<div class="t"><b>'+hhmm(s.start)+' – '+hhmm(s.end)+'</b></div></div>';
    });
    h+='</div>';

    // recent clock-ins
    h+='<div class="card"><h2>Recent clock-ins</h2>';
    if(!d.punches||!d.punches.length) h+='<div class="empty">No clock-ins yet.</div>';
    else d.punches.forEach(function(p){
      var right = p.open
        ? '<b style="color:#58c27d">in now</b> · '+ago(p.in)
        : '<b>'+p.hours.toFixed(2)+'h</b>';
      var times = clock(p.in)+' → '+(p.out?clock(p.out):'—');
      h+='<div class="prow"><div class="d">'+esc(dayName(p.in))+
        (p.source==="kiosk-offline"?'<span class="chip on">synced</span>':'')+
        '<small>'+times+'</small></div>'+
        '<div class="t">'+right+'</div></div>';
    });
    h+='</div>';

    h+='<a class="editbtn" href="/admin#team">Edit in Team (rate, email, PIN) ›</a>';
    root.innerHTML=h;

    // smart back: if we came from somewhere in-app, go back; else home
    var b=document.getElementById("back");
    if(document.referrer && document.referrer.indexOf(location.host)!==-1){
      b.addEventListener("click",function(ev){ ev.preventDefault(); history.back(); });
    }
  }

  function tile(n,l){ return '<div class="tile"><div class="n">'+n+'</div><div class="l">'+l+'</div></div>'; }
  function kv(k,v){ return '<div class="kv"><span class="k">'+k+'</span><span class="v">'+v+'</span></div>'; }

  load();
})();
