(function () {
  var root = document.getElementById("root"), open = {};
  function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,function(c){return({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c];});}
  function money(n){var x=Math.round(n||0);return (x<0?"-$":"$")+Math.abs(x).toLocaleString();}
  function money2(n){return (n<0?"-$":"$")+Math.abs(n||0).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});}
  var COL={pos:"#e0a33a",doordash:"#e24536",ubereats:"#3fbf6f",grubhub:"#f0632f"};

  function dlabel(iso, isToday){
    if(isToday) return "Today";
    var d=new Date(iso+"T12:00:00");
    return d.toLocaleDateString([], {weekday:"short", month:"short", day:"numeric"});
  }

  async function load(){
    var r;
    try{ r=await fetch("/api/sales/history?days=30",{credentials:"same-origin"}); }
    catch(e){ root.innerHTML='<div class="loading">Network error.</div>'; return; }
    if(r.status===401){ location.href="/owner/login"; return; }
    if(!r.ok){ root.innerHTML='<div class="loading">Couldn\'t load.</div>'; return; }
    render(await r.json());
  }

  function render(d){
    var days=d.days||[];
    if(!days.length){ root.innerHTML='<div class="empty">No sales recorded yet.<br>Once the feeder or daily reports run, your days show up here.</div>'; return; }
    var todayISO=d.today, td=new Date(todayISO+"T12:00:00"), dow=(td.getDay()+6)%7;
    var mon=new Date(td); mon.setDate(td.getDate()-dow);
    var monISO=mon.getFullYear()+"-"+("0"+(mon.getMonth()+1)).slice(-2)+"-"+("0"+mon.getDate()).slice(-2);
    var mpref=todayISO.slice(0,7), tN=0, wN=0, mN=0;
    days.forEach(function(x){
      if(x.day===todayISO) tN=x.net;
      if(x.day>=monISO && x.day<=todayISO) wN+=x.net;
      if(x.day.slice(0,7)===mpref) mN+=x.net;
    });
    function tile(lbl,v){return '<div class="stat"><div class="sv disp">'+money(v)+'</div><div class="sl">'+lbl+'</div></div>';}
    var html='<div class="strip">'+tile("Today",tN)+tile("This week",wN)+tile("This month",mN)+'</div>';

    days.forEach(function(x){
      var isOpen=!!open[x.day];
      var badge = x.is_today ? '<span class="badge live">live</span>'
                : (x.final ? '<span class="badge fin">final</span>' : '<span class="badge est">estimate</span>');
      html+='<div class="day'+(isOpen?" open":"")+'" data-day="'+esc(x.day)+'">'+
        '<div class="dhead"><div class="dl"><span class="dd">'+esc(dlabel(x.day,x.is_today))+'</span>'+badge+'</div>'+
        '<div class="dr"><b>'+money2(x.net)+'</b><span class="chev">▾</span></div></div>'+
        '<div class="body">'+
          x.channels.map(function(c){
            return '<div class="chrow"><span class="dot" style="background:'+(COL[c.source]||"#888")+'"></span>'+
              '<span class="cl">'+esc(c.label)+'</span>'+
              '<span class="cv">'+(c.has?money2(c.net):'<span class="muted">—</span>')+
              (c.orders?(' <span class="muted">· '+c.orders+' ord</span>'):"")+'</span></div>';
          }).join("")+
          '<div class="chrow tot"><span class="dot" style="background:transparent"></span>'+
          '<span class="cl">Total net</span><span class="cv">'+money2(x.net)+
          (x.gross&&Math.round(x.gross)!==Math.round(x.net)?(' <span class="muted">on '+money(x.gross)+' gross</span>'):"")+'</span></div>'+
        '</div></div>';
    });
    html+='<div class="note">Today is a live estimate from your dashboards. Past days lock to your official reports (POS shift, DoorDash, Grubhub, Uber) as they arrive.</div>';
    root.innerHTML=html;
  }

  document.addEventListener("click", function(e){
    var h=e.target.closest(".dhead"); if(!h) return;
    var el=h.parentNode, day=el.getAttribute("data-day");
    open[day]=!open[day];
    el.classList.toggle("open");
  });

  load();
  setInterval(load, 60000);
})();
