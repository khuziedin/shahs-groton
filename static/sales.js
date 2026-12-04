(function () {
  var pane = document.getElementById("pane-sales"), open = {};
  function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,function(c){return({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c];});}
  function money(n){var x=Math.round(n||0);return (x<0?"-$":"$")+Math.abs(x).toLocaleString();}
  function money2(n){return (n<0?"-$":"$")+Math.abs(n||0).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});}
  var COL={pos:"#e0a33a",doordash:"#e24536",ubereats:"#3fbf6f",grubhub:"#f0632f"};
  function toast(m){var t=document.getElementById("toast");t.textContent=m;t.classList.add("show");setTimeout(function(){t.classList.remove("show");},2600);}

  function dlabel(iso, isToday){
    if(isToday) return "Today";
    var d=new Date(iso+"T12:00:00");
    return d.toLocaleDateString([], {weekday:"short", month:"short", day:"numeric"});
  }
  function pct(cur,base){ if(!base) return null; return (cur-base)/base*100; }
  function chip(cur,base){
    var p=pct(cur,base);
    if(p===null) return '<span class="sd flatc">—</span>';
    var up=p>=0; return '<span class="sd '+(up?"up":"down")+'">'+(up?"▲":"▼")+" "+Math.abs(Math.round(p))+'%</span>';
  }

  async function load(){
    var r;
    try{ r=await fetch("/api/sales/history?days=120",{credentials:"same-origin"}); }
    catch(e){ pane.innerHTML='<div class="loading">Network error.</div>'; return; }
    if(r.status===401){ location.href="/owner/login"; return; }
    if(!r.ok){ pane.innerHTML='<div class="loading">Couldn\'t load.</div>'; return; }
    render(await r.json());
  }

  function render(d){
    var days=d.days||[];
    if(!days.length){ pane.innerHTML='<div class="empty">No sales recorded yet.<br>Once the live feed or backfill runs, your days show here.</div>'; return; }
    var byDay={}; days.forEach(function(x){ byDay[x.day]=x; });
    var todayISO=d.today, td=new Date(todayISO+"T12:00:00"), dow=(td.getDay()+6)%7;
    var mon=new Date(td); mon.setDate(td.getDate()-dow);
    function iso(dt){return dt.getFullYear()+"-"+("0"+(dt.getMonth()+1)).slice(-2)+"-"+("0"+dt.getDate()).slice(-2);}
    var monISO=iso(mon), lastMon=new Date(mon); lastMon.setDate(mon.getDate()-7); var lastMonISO=iso(lastMon);
    var lastSun=new Date(mon); lastSun.setDate(mon.getDate()-1); var lastSunISO=iso(lastSun);
    var mpref=todayISO.slice(0,7);

    var tN=0, wN=0, lwN=0, mN=0, mDays=0, best=null, chMix={};
    days.forEach(function(x){
      if(x.day===todayISO) tN=x.net;
      if(x.day>=monISO && x.day<=todayISO) wN+=x.net;
      if(x.day>=lastMonISO && x.day<=lastSunISO) lwN+=x.net;   // full last week
      if(x.day.slice(0,7)===mpref){ mN+=x.net; mDays++; if(!best||x.net>best.net) best=x;
        (x.channels||[]).forEach(function(c){ if(c.has) chMix[c.source]=(chMix[c.source]||0)+c.net; }); }
    });
    var avgDaily = mDays? mN/mDays : 0;

    // --- summary strip (net) ---
    function tile(lbl,v,extra){return '<div class="stat"><div class="sv disp">'+money(v)+'</div><div class="sl">'+lbl+'</div>'+(extra||"")+'</div>';}
    var html='<div class="strip">'+
      tile("Today",tN)+
      tile("This week",wN, chip(wN,lwN))+
      tile("This month",mN)+'</div>';

    // --- analytics card ---
    var mixKeys=Object.keys(chMix).sort(function(a,b){return chMix[b]-chMix[a];});
    var mixTot=mixKeys.reduce(function(s,k){return s+chMix[k];},0);
    html+='<div class="card"><h2>This month at a glance</h2>'+
      '<div class="kpis">'+
        '<div class="kpi"><div class="kv">'+money(avgDaily)+'</div><div class="kl">Avg / day</div></div>'+
        '<div class="kpi"><div class="kv">'+money(mN)+'</div><div class="kl">Month net</div></div>'+
        '<div class="kpi"><div class="kv">'+(best?money(best.net):"—")+'</div><div class="kl">Best day'+(best?' · '+dlabel(best.day,false).replace(/,.*/,''):'')+'</div></div>'+
      '</div>';
    if(mixTot>0){
      html+='<div class="mix" style="margin-top:14px">';
      mixKeys.forEach(function(k){
        var share=chMix[k]/mixTot*100, lab=({pos:"POS",doordash:"DoorDash",ubereats:"Uber Eats",grubhub:"Grubhub"})[k]||k;
        html+='<div class="mrow"><div class="ml"><span class="mk"><span class="mdot" style="background:'+(COL[k]||"#888")+'"></span>'+lab+'</span>'+
          '<span class="mv">'+money(chMix[k])+' · '+Math.round(share)+'%</span></div>'+
          '<div class="mtrack"><div class="mfill" style="width:'+Math.max(2,share)+'%;background:'+(COL[k]||"#888")+'"></div></div></div>';
      });
      html+='</div>';
    }
    html+='</div>';

    // --- day history ---
    html+='<div class="card" style="padding:14px 15px 6px"><h2 style="margin-bottom:4px">Daily history</h2></div>';
    days.forEach(function(x){
      var isOpen=!!open[x.day];
      var badge = x.is_today ? '<span class="badge live">live</span>'
                : (x.final ? '<span class="badge fin">final</span>' : '<span class="badge est">pending</span>');
      var lw=byDay[isoMinus(x.day,7)];
      var dayChip = lw? chip(x.net, lw.net) : '';
      html+='<div class="day'+(isOpen?" open":"")+'" data-day="'+esc(x.day)+'">'+
        '<div class="dhead"><div class="dl"><span class="dd">'+esc(dlabel(x.day,x.is_today))+'</span>'+badge+'</div>'+
        '<div class="dr"><div style="text-align:right"><b>'+money2(x.net)+'</b>'+
          (x.gross&&Math.round(x.gross)!==Math.round(x.net)?'<div class="dgro">'+money(x.gross)+' gross</div>':'')+
        '</div><span class="chev">▾</span></div></div>'+
        '<div class="body">'+dayDetail(x, lw)+'</div></div>';
    });

    html+='<button class="btn" id="mailBtn">✉ Email yesterday\'s sales report</button>';
    html+='<div class="note">Today is live from your dashboards. Past days lock in once closed. Tap a day for the full breakdown.</div>';
    pane.innerHTML=html;

    var mb=document.getElementById("mailBtn");
    if(mb) mb.onclick=async function(){ mb.disabled=true; var o=mb.textContent; mb.textContent="Sending…";
      try{ var rr=await fetch("/api/sales/report_test",{method:"POST",credentials:"same-origin"}); var jj=await rr.json();
        toast(jj.ok?("Sent report for "+jj.day):("Failed: "+(jj.msg||"error"))); }catch(e){ toast("Network error"); }
      mb.disabled=false; mb.textContent=o; };
  }

  function isoMinus(iso,n){ var d=new Date(iso+"T12:00:00"); d.setDate(d.getDate()-n);
    return d.getFullYear()+"-"+("0"+(d.getMonth()+1)).slice(-2)+"-"+("0"+d.getDate()).slice(-2); }

  function dayDetail(x, lw){
    var chs=(x.channels||[]).slice().filter(function(c){return c.has;});
    var maxNet=chs.reduce(function(m,c){return Math.max(m,c.net);},0)||1;
    var h="";
    (x.channels||[]).forEach(function(c){
      var col=COL[c.source]||"#888";
      if(!c.has){
        h+='<div class="drow"><span class="dot" style="background:'+col+';opacity:.3"></span>'+
           '<div class="cinfo"><div class="cname" style="color:#6f675c">'+esc(c.label)+'</div><div class="cmeta">no data</div></div>'+
           '<div class="cvals"><div class="cnet" style="color:#6f675c">—</div></div></div>';
        return;
      }
      var share=x.net? c.net/x.net*100:0, aov=c.orders? c.gross/c.orders:0;
      h+='<div class="drow"><span class="dot" style="background:'+col+'"></span>'+
        '<div class="cinfo"><div class="cname">'+esc(c.label)+'</div>'+
          '<div class="cmeta">'+(c.orders?c.orders+' orders · '+money2(aov)+'/order · ':'')+Math.round(share)+'% of day</div>'+
          '<div class="cbar"><div class="cbarf" style="width:'+Math.max(3,c.net/maxNet*100)+'%;background:'+col+'"></div></div>'+
        '</div>'+
        '<div class="cvals"><div class="cnet">'+money2(c.net)+'</div>'+
          (c.gross&&Math.round(c.gross)!==Math.round(c.net)?'<div class="cgro">'+money2(c.gross)+' gross</div>':'')+
        '</div></div>';
    });
    var dAov = x.orders? x.gross/x.orders:0;
    var cmp = lw? ('<div class="tvc '+(x.net>=lw.net?"up":"down")+'">'+(x.net>=lw.net?"▲":"▼")+" "+
             Math.abs(Math.round(pct(x.net,lw.net)||0))+'% vs last '+new Date(x.day+"T12:00:00").toLocaleDateString([],{weekday:"short"})+'</div>')
             : '';
    h+='<div class="dtot"><div class="tl">Day total<small>'+(x.orders?x.orders+' orders · '+money2(dAov)+' avg order':'')+'</small></div>'+
       '<div class="tv"><div class="tvn">'+money2(x.net)+'</div>'+
       (x.gross&&Math.round(x.gross)!==Math.round(x.net)?'<div class="cgro">'+money2(x.gross)+' gross</div>':'')+
       cmp+'</div></div>';
    return h;
  }

  // expand/collapse
  document.addEventListener("click", function(e){
    var h=e.target.closest(".dhead"); if(!h) return;
    var el=h.parentNode, day=el.getAttribute("data-day");
    open[day]=!open[day]; el.classList.toggle("open");
  });

  // ---- Items tab ----
  var itemsPeriod = "today", itemsLoaded = false;
  var CHLAB = {pos:"POS", doordash:"DoorDash", ubereats:"Uber", grubhub:"Grubhub"};
  async function loadItems(){
    var el = document.getElementById("pane-items"); if(!el) return;
    var head = '<div class="seg" id="iseg">'+
      ['today','week','month'].map(function(p){
        return '<button data-ip="'+p+'"'+(p===itemsPeriod?' class="on"':'')+'>'+
          (p==='today'?'Today':p==='week'?'This week':'This month')+'</button>';}).join('')+'</div>';
    var r;
    try{ r = await fetch("/api/items/summary?period="+itemsPeriod,{credentials:"same-origin"}); }
    catch(e){ el.innerHTML = head+'<div class="empty">Network error.</div>'; wireSeg(); return; }
    if(r.status===401){ location.href="/owner/login"; return; }
    if(!r.ok){ el.innerHTML = head+'<div class="empty">Couldn\'t load.</div>'; wireSeg(); return; }
    var d = await r.json(), items = d.items||[];
    var h = head;
    if(!items.length){
      h += '<div class="empty">No item data yet for this period.<br>Items populate once the item feed runs.</div>';
      el.innerHTML = h; wireSeg(); return;
    }
    var maxQ = items[0].qty||1, totalQ = items.reduce(function(s,x){return s+x.qty;},0);
    h += '<div class="card" style="padding:14px 15px 6px"><h2 style="margin-bottom:2px">Items sold · '+
         Math.round(totalQ).toLocaleString()+' total</h2></div>';
    items.forEach(function(it,i){
      var chips = Object.keys(it.by||{}).sort(function(a,b){return it.by[b]-it.by[a];}).map(function(k){
        return '<span class="ichip"><span class="idot" style="background:'+(COL[k]||"#888")+'"></span>'+
               CHLAB[k]+' '+Math.round(it.by[k])+'</span>';}).join('');
      h += '<div class="irow"><div class="irank">'+(i+1)+'</div>'+
        '<div class="iinfo"><div class="iname">'+esc(it.item)+'</div>'+
          (chips?'<div class="ichips">'+chips+'</div>':'')+'</div>'+
        '<div class="iqty"><b>'+Math.round(it.qty)+'</b>'+(it.sales?'<small>'+money(it.sales)+'</small>':'')+'</div></div>';
    });
    el.innerHTML = h; wireSeg();
  }
  function wireSeg(){
    var seg = document.getElementById("iseg"); if(!seg) return;
    seg.addEventListener("click", function(e){
      var b = e.target.closest("button"); if(!b) return;
      itemsPeriod = b.getAttribute("data-ip"); loadItems();
    });
  }

  // tabs: Sales | Items | Finances (iframe lazy-load + auto height)
  var finLoaded=false, frame=document.getElementById("finframe");
  window.addEventListener("message", function(ev){
    if(ev.data && ev.data.shFinH){ frame.style.height=(ev.data.shFinH+20)+"px"; }
  });
  document.getElementById("tabs").addEventListener("click", function(e){
    var b=e.target.closest("button"); if(!b) return;
    var p=b.getAttribute("data-p");
    [].forEach.call(this.querySelectorAll("button"),function(x){x.classList.toggle("on",x===b);});
    document.getElementById("pane-sales").classList.toggle("on",p==="sales");
    document.getElementById("pane-items").classList.toggle("on",p==="items");
    document.getElementById("pane-fin").classList.toggle("on",p==="fin");
    document.querySelector(".top .sub").textContent =
      p==="fin" ? "Profit & loss — configure under settings"
      : p==="items" ? "What's selling across every channel"
      : "Live totals & day-by-day history";
    if(p==="fin" && !finLoaded){ finLoaded=true; frame.src="/finances?embed=1"; }
    if(p==="items" && !itemsLoaded){ itemsLoaded=true; loadItems(); }
  });

  load();
  setInterval(function(){ if(document.getElementById("pane-sales").classList.contains("on")) load(); }, 60000);
})();
