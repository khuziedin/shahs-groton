(function () {
  var pane = document.getElementById("pane-sales"), open = {};
  function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,function(c){return({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c];});}
  function money(n){var x=Math.round(n||0);return (x<0?"-$":"$")+Math.abs(x).toLocaleString();}
  function money2(n){return (n<0?"-$":"$")+Math.abs(n||0).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});}
  var COL={pos:"#e0a33a",doordash:"#e24536",ubereats:"#3fbf6f",grubhub:"#f0632f"};
  var CHLAB={pos:"POS",doordash:"DoorDash",ubereats:"Uber Eats",grubhub:"Grubhub"};
  var GOLD="#e0a33a", CMPCOL="#4a4034";
  function toast(m){var t=document.getElementById("toast");t.textContent=m;t.classList.add("show");setTimeout(function(){t.classList.remove("show");},2600);}
  function pct(cur,base){ if(!base) return null; return (cur-base)/base*100; }
  function chip(cur,base){
    var p=pct(cur,base);
    if(p===null) return '<span class="sd flatc">—</span>';
    var up=p>=0; return '<span class="sd '+(up?"up":"down")+'">'+(up?"▲":"▼")+" "+Math.abs(Math.round(p))+'%</span>';
  }

  // date helpers (local, noon-anchored to dodge DST)
  function D(iso){ return new Date(iso+"T12:00:00"); }
  function iso(dt){ return dt.getFullYear()+"-"+("0"+(dt.getMonth()+1)).slice(-2)+"-"+("0"+dt.getDate()).slice(-2); }
  function addDays(dt,n){ var d=new Date(dt); d.setDate(d.getDate()+n); return d; }
  function mondayOf(dt){ var dow=(dt.getDay()+6)%7; return addDays(dt,-dow); }
  var WD=["Mon","Tue","Wed","Thu","Fri","Sat","Sun"], WD1=["M","T","W","T","F","S","S"];
  var MON=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];

  // ---- state ----
  var mode="week", anchor=null, TODAY=null, histCache=null;

  // ===== SVG charts =====
  function svgBars(vals, cmp, labels, hlIdx){
    var W=324, H=132, padB=20, padT=14, n=vals.length;
    var mx=Math.max.apply(null, vals.concat(cmp||[]).concat([1]));
    var gap=6, bw=(W-(n+1)*gap)/n, innerH=H-padB-padT;
    var s='<svg class="chart" viewBox="0 0 '+W+' '+H+'" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg" style="height:132px">';
    for(var i=0;i<n;i++){
      var x=gap+i*(bw+gap);
      if(cmp){ var ch=Math.max(0,cmp[i]/mx*innerH); s+='<rect x="'+(x+bw*0.18).toFixed(1)+'" y="'+(padT+innerH-ch).toFixed(1)+'" width="'+(bw*0.64).toFixed(1)+'" height="'+ch.toFixed(1)+'" rx="2" fill="'+CMPCOL+'"/>'; }
      var h=Math.max(vals[i]>0?3:0, vals[i]/mx*innerH);
      var col=(hlIdx===i)?"#f4c66a":GOLD;
      s+='<rect x="'+x.toFixed(1)+'" y="'+(padT+innerH-h).toFixed(1)+'" width="'+bw.toFixed(1)+'" height="'+h.toFixed(1)+'" rx="3" fill="'+col+'"/>';
      s+='<text x="'+(x+bw/2).toFixed(1)+'" y="'+(H-6)+'" text-anchor="middle" font-size="10" fill="#8a8072" font-family="IBM Plex Sans,sans-serif">'+esc(labels[i])+'</text>';
    }
    s+='</svg>'; return s;
  }
  function svgArea(vals, labels){
    var W=324, H=140, padB=20, padT=12, padL=4, padR=4, n=vals.length;
    if(n<2){ return svgBars(vals, null, labels, -1); }
    var mx=Math.max.apply(null, vals.concat([1])), innerH=H-padB-padT, innerW=W-padL-padR;
    function X(i){ return padL + i*(innerW/(n-1)); }
    function Y(v){ return padT + innerH - (v/mx*innerH); }
    var line="", area="M "+X(0).toFixed(1)+" "+(padT+innerH).toFixed(1)+" ";
    for(var i=0;i<n;i++){ var cmd=(i===0?"M":"L")+" "+X(i).toFixed(1)+" "+Y(vals[i]).toFixed(1)+" "; line+=cmd; area+="L "+X(i).toFixed(1)+" "+Y(vals[i]).toFixed(1)+" "; }
    area+="L "+X(n-1).toFixed(1)+" "+(padT+innerH).toFixed(1)+" Z";
    var s='<svg class="chart" viewBox="0 0 '+W+' '+H+'" xmlns="http://www.w3.org/2000/svg" style="height:140px">';
    s+='<defs><linearGradient id="ag" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="'+GOLD+'" stop-opacity=".42"/><stop offset="1" stop-color="'+GOLD+'" stop-opacity="0"/></linearGradient></defs>';
    s+='<path d="'+area+'" fill="url(#ag)"/><path d="'+line+'" fill="none" stroke="'+GOLD+'" stroke-width="2.2" stroke-linejoin="round"/>';
    // sparse x labels
    var step=Math.ceil(n/6);
    for(var j=0;j<n;j+=step){ s+='<text x="'+X(j).toFixed(1)+'" y="'+(H-6)+'" text-anchor="middle" font-size="10" fill="#8a8072" font-family="IBM Plex Sans,sans-serif">'+esc(labels[j])+'</text>'; }
    // peak dot
    var pk=0; for(var k=1;k<n;k++) if(vals[k]>vals[pk]) pk=k;
    if(vals[pk]>0) s+='<circle cx="'+X(pk).toFixed(1)+'" cy="'+Y(vals[pk]).toFixed(1)+'" r="3.2" fill="#f4c66a"/>';
    s+='</svg>'; return s;
  }

  // ===== data =====
  async function fetchRange(start,end){
    var r=await fetch("/api/sales/range?start="+start+"&end="+end,{credentials:"same-origin"});
    if(r.status===401){ location.href="/owner/login"; throw 0; }
    if(!r.ok) throw 0;
    return r.json();
  }
  async function ensureHist(){
    if(histCache) return histCache;
    try{ var r=await fetch("/api/sales/history?days=120",{credentials:"same-origin"}); if(r.ok){ histCache=await r.json(); } }catch(e){}
    return histCache;
  }

  function periodWindow(){
    if(mode==="week"){
      var mon=mondayOf(anchor), sun=addDays(mon,6);
      return {start:iso(mon), end:iso(sun), rawEnd:iso(sun), mon:mon, sun:sun};
    } else {
      var first=new Date(anchor.getFullYear(),anchor.getMonth(),1,12),
          last=new Date(anchor.getFullYear(),anchor.getMonth()+1,0,12);
      return {start:iso(first), end:iso(last), first:first, last:last};
    }
  }
  function atEnd(){
    // disable "next" when the next period would be entirely in the future
    var t=D(TODAY);
    if(mode==="week"){ return mondayOf(anchor).getTime() >= mondayOf(t).getTime(); }
    return (anchor.getFullYear()>t.getFullYear() || (anchor.getFullYear()===t.getFullYear() && anchor.getMonth()>=t.getMonth()));
  }

  async function load(){
    if(!anchor){
      // bootstrap: get today from a tiny range call
      try{ var boot=await fetchRange(iso(new Date()), iso(new Date())); TODAY=boot.today; anchor=D(TODAY); }
      catch(e){ pane.innerHTML='<div class="loading">Couldn\'t load.</div>'; return; }
    }
    var win=periodWindow();
    var fetchEnd = (win.end>TODAY)? TODAY : win.end;   // don't ask for future tail
    var data;
    try{ data=await fetchRange(win.start, fetchEnd); }
    catch(e){ if(e!==0) pane.innerHTML='<div class="loading">Couldn\'t load.</div>'; return; }
    await ensureHist();
    render(data, win);
  }

  function navHTML(win){
    var label, sub;
    if(mode==="week"){
      var mon=win.mon, sun=win.sun, sameM=mon.getMonth()===sun.getMonth();
      label = MON[mon.getMonth()]+" "+mon.getDate()+" – "+(sameM?"":MON[sun.getMonth()]+" ")+sun.getDate();
      var isThis = mondayOf(D(TODAY)).getTime()===mon.getTime();
      sub = isThis? "This week · Mon–Sun" : "Week · Mon–Sun";
    } else {
      label = ["January","February","March","April","May","June","July","August","September","October","November","December"][win.first.getMonth()]+" "+win.first.getFullYear();
      var t=D(TODAY); sub = (t.getMonth()===win.first.getMonth()&&t.getFullYear()===win.first.getFullYear())? "This month" : "Full month";
    }
    return '<div class="modeseg" id="modeseg">'+
        '<button data-m="week"'+(mode==="week"?' class="on"':'')+'>Weekly</button>'+
        '<button data-m="month"'+(mode==="month"?' class="on"':'')+'>Monthly</button></div>'+
      '<div class="nav"><button id="navPrev">‹</button>'+
        '<div class="rng"><div class="r1 disp">'+esc(label)+'</div><div class="r2">'+esc(sub)+'</div></div>'+
        '<button id="navNext"'+(atEnd()?' disabled':'')+'>›</button></div>';
  }

  function render(data, win){
    var days=(data.cur&&data.cur.days)||[], tot=(data.cur&&data.cur.total)||{net:0,gross:0,orders:0,active_days:0};
    var ptot=(data.prev&&data.prev.total)||{net:0,gross:0,orders:0};
    var html=navHTML(win);

    var avg = tot.active_days? tot.net/tot.active_days : 0;
    function tile(lbl,v,extra){return '<div class="stat"><div class="sv disp">'+money(v)+'</div><div class="sl">'+lbl+'</div>'+(extra||"")+'</div>';}
    html+='<div class="strip">'+
      tile(mode==="week"?"Week net":"Month net", tot.net, chip(tot.net, ptot.net))+
      tile("Orders", tot.orders, chip(tot.orders, ptot.orders))+
      tile("Avg / day", avg)+'</div>';

    // ---- chart card ----
    if(mode==="week"){
      var cur7=[], cmp7=[], prevDays=(data.prev&&data.prev.days)||[];
      for(var i=0;i<7;i++){ cur7.push(days[i]?days[i].net:0); cmp7.push(prevDays[i]?prevDays[i].net:0); }
      html+='<div class="card"><h2>Net by day — this week vs last</h2>'+
        svgBars(cur7, cmp7, WD1, -1)+
        '<div class="clegend"><span><i style="background:'+GOLD+'"></i>This week</span><span><i style="background:'+CMPCOL+'"></i>Last week</span></div></div>';
    } else {
      var vals=days.map(function(x){return x.net;}), labs=days.map(function(x){return String(D(x.day).getDate());});
      html+='<div class="card"><h2>Daily net — '+esc(["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"][win.first.getMonth()])+'</h2>'+
        svgArea(vals, labs)+'</div>';
    }

    // ---- busiest weekday (timing) from 120-day history ----
    if(histCache && histCache.days){
      var sums=[0,0,0,0,0,0,0], cnts=[0,0,0,0,0,0,0];
      histCache.days.forEach(function(x){ if(x.net>0 && !x.is_today){ var wd=(D(x.day).getDay()+6)%7; sums[wd]+=x.net; cnts[wd]++; } });
      var avgs=sums.map(function(s,i){return cnts[i]?s/cnts[i]:0;});
      if(avgs.some(function(v){return v>0;})){
        var bi=0; for(var q=1;q<7;q++) if(avgs[q]>avgs[bi]) bi=q;
        html+='<div class="card"><h2>When you\'re busiest · avg net by weekday</h2>'+
          svgBars(avgs, null, WD1, bi)+
          '<div class="note" style="padding-top:8px">Busiest day: <b style="color:#e7ddcd">'+WD[bi]+'</b> (~'+money(avgs[bi])+' avg). Based on the last ~17 weeks.</div></div>';
      }
    }

    // ---- channel mix ----
    var chans=(data.cur&&data.cur.channels)||[];
    var mixTot=chans.reduce(function(s,c){return s+Math.max(0,c.net);},0);
    if(mixTot>0){
      var pch={}; ((data.prev&&data.prev.channels)||[]).forEach(function(c){pch[c.source]=c.net;});
      html+='<div class="card"><h2>Channel mix</h2><div class="mix">';
      chans.slice().sort(function(a,b){return b.net-a.net;}).forEach(function(c){
        if(c.net<=0) return;
        var share=c.net/mixTot*100;
        html+='<div class="mrow"><div class="ml"><span class="mk"><span class="mdot" style="background:'+(COL[c.source]||"#888")+'"></span>'+esc(c.label)+'</span>'+
          '<span class="mv">'+money(c.net)+' · '+Math.round(share)+'% '+chip(c.net,pch[c.source])+'</span></div>'+
          '<div class="mtrack"><div class="mfill" style="width:'+Math.max(2,share)+'%;background:'+(COL[c.source]||"#888")+'"></div></div></div>';
      });
      html+='</div></div>';
    }

    // ---- list: week -> days (expandable), month -> weeks (drill) ----
    if(mode==="week"){
      var best=null; days.forEach(function(x){ if(x.has && (!best||x.net>best.net)) best=x; });
      html+='<div class="card" style="padding:14px 15px 6px"><h2 style="margin-bottom:4px">Day by day — tap for channels</h2></div>';
      days.forEach(function(x){
        var isOpen=!!open[x.day];
        var badge = x.is_today ? '<span class="badge live">live</span>' : (x.has? '' : '<span class="badge est">no data</span>');
        var star = (best && x.day===best.day && x.net>0)? ' <span style="color:#f4c66a">★</span>':'';
        html+='<div class="day'+(isOpen?" open":"")+'" data-day="'+esc(x.day)+'">'+
          '<div class="dhead"><div class="dl"><span class="dd">'+esc(WD[x.dow]+" "+D(x.day).getDate())+star+'</span>'+badge+'</div>'+
          '<div class="dr"><div style="text-align:right"><b>'+money2(x.net)+'</b>'+
            (x.orders?'<div class="dgro">'+x.orders+' orders</div>':'')+
          '</div><span class="chev">▾</span></div></div>'+
          '<div class="body">'+dayDetail(x)+'</div></div>';
      });
    } else {
      // group loaded days into Mon–Sun weeks that overlap this month
      var wmap={};
      days.forEach(function(x){ var mk=iso(mondayOf(D(x.day))); (wmap[mk]=wmap[mk]||{mon:mk,net:0,orders:0,days:0}); wmap[mk].net+=x.net; wmap[mk].orders+=x.orders; if(x.has)wmap[mk].days++; });
      var weeks=Object.keys(wmap).sort().map(function(k){return wmap[k];});
      var wmax=weeks.reduce(function(m,w){return Math.max(m,w.net);},0)||1;
      html+='<div class="card" style="padding:14px 15px 6px"><h2 style="margin-bottom:4px">Weeks — tap to open</h2></div>';
      weeks.forEach(function(w){
        var mon=D(w.mon), sun=addDays(mon,6);
        var lab=MON[mon.getMonth()]+" "+mon.getDate()+" – "+(mon.getMonth()===sun.getMonth()?"":MON[sun.getMonth()]+" ")+sun.getDate();
        html+='<div class="wkrow" data-mon="'+esc(w.mon)+'">'+
          '<div class="wkinfo"><div class="wkname">'+esc(lab)+'</div>'+
            '<div class="wkmeta">'+w.orders+' orders · '+w.days+' day'+(w.days===1?'':'s')+'</div>'+
            '<div class="wkbar"><div class="wkbarf" style="width:'+Math.max(3,w.net/wmax*100)+'%"></div></div></div>'+
          '<div class="wkvals"><b>'+money(w.net)+'</b><span class="wkchev">›</span></div></div>';
      });
    }

    // ---- actions ----
    html+='<button class="btn" id="mailDaily">✉ Email yesterday\'s sales report</button>';
    html+='<button class="btn" id="mailWeekly">✉ Email last week\'s recap</button>';
    html+='<div class="note">Today is live from your dashboards; past days lock once closed. '+
      (mode==="month"?'Tap a week to open it, then a day for channels.':'Tap a day for the channel breakdown.')+'</div>';

    pane.innerHTML=html;
    wireSales();
  }

  function dayDetail(x){
    var chs=(x.channels||[]);
    var maxNet=chs.reduce(function(m,c){return Math.max(m,c.net);},0)||1;
    var h="";
    chs.forEach(function(c){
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
    h+='<div class="dtot"><div class="tl">Day total<small>'+(x.orders?x.orders+' orders · '+money2(dAov)+' avg order':'')+'</small></div>'+
       '<div class="tv"><div class="tvn">'+money2(x.net)+'</div>'+
       (x.gross&&Math.round(x.gross)!==Math.round(x.net)?'<div class="cgro">'+money2(x.gross)+' gross</div>':'')+
       '</div></div>';
    return h;
  }

  function wireSales(){
    var ms=document.getElementById("modeseg");
    if(ms) ms.addEventListener("click",function(e){ var b=e.target.closest("button"); if(!b)return;
      var m=b.getAttribute("data-m"); if(m===mode) return; mode=m; open={}; load(); });
    var pv=document.getElementById("navPrev"), nx=document.getElementById("navNext");
    if(pv) pv.onclick=function(){ anchor = (mode==="week")? addDays(anchor,-7) : new Date(anchor.getFullYear(),anchor.getMonth()-1,15,12); open={}; load(); };
    if(nx) nx.onclick=function(){ if(atEnd())return; anchor=(mode==="week")? addDays(anchor,7) : new Date(anchor.getFullYear(),anchor.getMonth()+1,15,12); open={}; load(); };
    [].forEach.call(pane.querySelectorAll(".dhead"),function(hd){ hd.onclick=function(){
      var el=hd.parentNode, day=el.getAttribute("data-day"); open[day]=!open[day]; el.classList.toggle("open"); }; });
    [].forEach.call(pane.querySelectorAll(".wkrow"),function(w){ w.onclick=function(){
      mode="week"; anchor=D(w.getAttribute("data-mon")); open={}; load(); window.scrollTo({top:0,behavior:"smooth"}); }; });
    var md=document.getElementById("mailDaily");
    if(md) md.onclick=async function(){ md.disabled=true; var o=md.textContent; md.textContent="Sending…";
      try{ var rr=await fetch("/api/sales/report_test?kind=daily",{method:"POST",credentials:"same-origin"}); var jj=await rr.json();
        toast(jj.ok?("Sent report for "+jj.day):("Failed: "+(jj.msg||"error"))); }catch(e){ toast("Network error"); }
      md.disabled=false; md.textContent=o; };
    var mw=document.getElementById("mailWeekly");
    if(mw) mw.onclick=async function(){ mw.disabled=true; var o=mw.textContent; mw.textContent="Sending…";
      try{ var rr=await fetch("/api/sales/report_test?kind=weekly",{method:"POST",credentials:"same-origin"}); var jj=await rr.json();
        toast(jj.ok?"Weekly recap sent":("Failed: "+(jj.msg||"error"))); }catch(e){ toast("Network error"); }
      mw.disabled=false; mw.textContent=o; };
  }

  // ---- Items tab (unchanged) ----
  var itemsPeriod = "today", itemsLoaded = false;
  var ICHLAB = {pos:"POS", doordash:"DoorDash", ubereats:"Uber", grubhub:"Grubhub"};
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
    var totalQ = items.reduce(function(s,x){return s+x.qty;},0);
    h += '<div class="card" style="padding:14px 15px 6px"><h2 style="margin-bottom:2px">Items sold · '+
         Math.round(totalQ).toLocaleString()+' total</h2></div>';
    items.forEach(function(it,i){
      var chips = Object.keys(it.by||{}).sort(function(a,b){return it.by[b]-it.by[a];}).map(function(k){
        return '<span class="ichip"><span class="idot" style="background:'+(COL[k]||"#888")+'"></span>'+
               ICHLAB[k]+' '+Math.round(it.by[k])+'</span>';}).join('');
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

  // tabs: Sales | Items | Finances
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
      : "Weekly & monthly sales, by channel";
    if(p==="fin" && !finLoaded){ finLoaded=true; frame.src="/finances?embed=1"; }
    if(p==="items" && !itemsLoaded){ itemsLoaded=true; loadItems(); }
  });

  load();
  setInterval(function(){
    if(mode==="week" && anchor && TODAY && mondayOf(anchor).getTime()===mondayOf(D(TODAY)).getTime()
       && document.getElementById("pane-sales").classList.contains("on")) load();
  }, 60000);
})();
