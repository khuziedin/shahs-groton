(function () {
  var pane = document.getElementById("pane-sales"), open = {};
  function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,function(c){return({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c];});}
  function money(n){var x=Math.round(n||0);return (x<0?"-$":"$")+Math.abs(x).toLocaleString();}
  function money2(n){return (n<0?"-$":"$")+Math.abs(n||0).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});}
  function num(n){return Math.round(n||0).toLocaleString();}
  var COL={pos:"#e0a33a",doordash:"#e24536",ubereats:"#3fbf6f",grubhub:"#f0632f"};
  var GOLD="#e0a33a", LAST="#8a7d66";
  function toast(m){var t=document.getElementById("toast");t.textContent=m;t.classList.add("show");setTimeout(function(){t.classList.remove("show");},2600);}
  function pct(cur,base){ if(!base) return null; return (cur-base)/base*100; }
  function deltaHTML(cur,base){
    var p=pct(cur,base);
    if(p===null) return '<span class="flatc">— no prior</span>';
    var up=p>=0; return '<span class="'+(up?"up":"down")+'">'+(up?"▲":"▼")+" "+Math.abs(Math.round(p))+'%</span>';
  }

  function D(iso){ return new Date(iso+"T12:00:00"); }
  function iso(dt){ return dt.getFullYear()+"-"+("0"+(dt.getMonth()+1)).slice(-2)+"-"+("0"+dt.getDate()).slice(-2); }
  function addDays(dt,n){ var d=new Date(dt); d.setDate(d.getDate()+n); return d; }
  function mondayOf(dt){ var dow=(dt.getDay()+6)%7; return addDays(dt,-dow); }
  function clampToday(dt){ var t=D(TODAY); return dt>t? new Date(t): dt; }
  var WD=["Mon","Tue","Wed","Thu","Fri","Sat","Sun"], WD1=["M","T","W","T","F","S","S"];
  var WDFULL=["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"];
  var MON=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
  var MONFULL=["January","February","March","April","May","June","July","August","September","October","November","December"];

  var mode="day", anchor=null, TODAY=null, histCache=null;

  // ===== charts =====
  function cumulative(nets, cutLen){
    // running total; indices >= cutLen -> null (not yet reached)
    var out=[], run=0;
    for(var i=0;i<nets.length;i++){ if(cutLen!=null && i>=cutLen){ out.push(null); } else { run+=(nets[i]||0); out.push(run); } }
    return out;
  }
  function svgDualLine(a, b, labels, aLab, bLab){
    var W=324,H=150,padT=12,padB=22,padL=6,padR=6,n=Math.max(a.length,b.length);
    var all=a.concat(b).filter(function(v){return v!=null;});
    var mx=Math.max.apply(null, all.concat([1]));
    var innerH=H-padT-padB, innerW=W-padL-padR;
    function X(i){ return n<=1?padL:padL+i*(innerW/(n-1)); }
    function Y(v){ return padT+innerH-(v/mx*innerH); }
    function path(arr,close){
      var d="",started=false,firstX=0,lastX=0,lastDef=-1;
      for(var i=0;i<arr.length;i++){ if(arr[i]==null) continue; var x=X(i),y=Y(arr[i]);
        if(!started){d+="M "+x.toFixed(1)+" "+y.toFixed(1)+" ";started=true;firstX=x;} else {d+="L "+x.toFixed(1)+" "+y.toFixed(1)+" ";}
        lastX=x; lastDef=i; }
      if(close && started){ d+="L "+lastX.toFixed(1)+" "+(padT+innerH).toFixed(1)+" L "+firstX.toFixed(1)+" "+(padT+innerH).toFixed(1)+" Z"; }
      return {d:d,lastX:lastX,lastDef:lastDef};
    }
    var pa=path(a,false), paF=path(a,true), pb=path(b,false);
    var s='<svg class="chart" viewBox="0 0 '+W+' '+H+'" xmlns="http://www.w3.org/2000/svg" style="height:150px">';
    s+='<defs><linearGradient id="dg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="'+GOLD+'" stop-opacity=".30"/><stop offset="1" stop-color="'+GOLD+'" stop-opacity="0"/></linearGradient></defs>';
    if(paF.d) s+='<path d="'+paF.d+'" fill="url(#dg)"/>';
    if(pb.d) s+='<path d="'+pb.d+'" fill="none" stroke="'+LAST+'" stroke-width="2" stroke-dasharray="5 4" stroke-linejoin="round"/>';
    if(pa.d) s+='<path d="'+pa.d+'" fill="none" stroke="'+GOLD+'" stroke-width="2.6" stroke-linejoin="round"/>';
    if(pa.lastDef>=0 && a[pa.lastDef]!=null){ s+='<circle cx="'+X(pa.lastDef).toFixed(1)+'" cy="'+Y(a[pa.lastDef]).toFixed(1)+'" r="3.4" fill="#f4c66a"/>'; }
    var step=Math.max(1,Math.ceil(n/6));
    for(var j=0;j<n;j+=step){ if(labels[j]==null) continue; s+='<text x="'+X(j).toFixed(1)+'" y="'+(H-6)+'" text-anchor="middle" font-size="10" fill="#8a8072" font-family="IBM Plex Sans,sans-serif">'+esc(labels[j])+'</text>'; }
    s+='</svg>';
    s+='<div class="clegend"><span><i style="background:'+GOLD+'"></i>'+esc(aLab)+'</span><span><i class="dash"></i>'+esc(bLab)+'</span></div>';
    return s;
  }
  function rankedBars(items){ // [{label, v, hot}]
    var mx=items.reduce(function(m,x){return Math.max(m,x.v);},0)||1, h="";
    items.forEach(function(x){
      h+='<div class="rk'+(x.hot?" hot":"")+'"><div class="rkn">'+esc(x.label)+'</div>'+
         '<div class="rkt"><div class="rkf" style="width:'+Math.max(2,x.v/mx*100)+'%"></div></div>'+
         '<div class="rkv">'+money(x.v)+'</div></div>';
    });
    return h;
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
  async function boot(){
    var b=await fetchRange(iso(new Date()), iso(new Date())); TODAY=b.today;
  }

  function modeSeg(){
    return '<div class="modeseg" id="modeseg">'+
      '<button data-m="day"'+(mode==="day"?' class="on"':'')+'>Daily</button>'+
      '<button data-m="week"'+(mode==="week"?' class="on"':'')+'>Weekly</button>'+
      '<button data-m="month"'+(mode==="month"?' class="on"':'')+'>Monthly</button></div>';
  }
  function navBar(label, sub, nextDisabled){
    return '<div class="nav"><button id="navPrev">‹</button>'+
      '<div class="rng"><div class="r1 disp">'+esc(label)+'</div><div class="r2">'+esc(sub)+'</div></div>'+
      '<button id="navNext"'+(nextDisabled?' disabled':'')+'>›</button></div>';
  }

  async function load(){
    if(!anchor){ try{ await boot(); anchor=D(TODAY); }catch(e){ if(e!==0) pane.innerHTML='<div class="loading">Couldn\'t load.</div>'; return; } }
    try{
      if(mode==="day") await renderDay();
      else if(mode==="week") await renderWeek();
      else await renderMonth();
    }catch(e){ if(e!==0) pane.innerHTML='<div class="loading">Couldn\'t load.</div>'; }
    wireSales();
  }

  // ---------- DAILY ----------
  async function renderDay(){
    var day=clampToday(anchor), dk=iso(day), isToday=(dk===TODAY);
    var mon=mondayOf(day), wtdEnd=dk;
    var m1=new Date(day.getFullYear(),day.getMonth(),1,12), mtdEnd=dk;
    var lm1=new Date(day.getFullYear(),day.getMonth()-1,1,12);
    var lmSame=new Date(day.getFullYear(),day.getMonth()-1,day.getDate(),12);
    var lmEnd=new Date(day.getFullYear(),day.getMonth(),0,12); if(lmSame>lmEnd) lmSame=lmEnd;
    // fetches
    var wtd=await fetchRange(iso(mon), wtdEnd);          // this week Mon..day (+prev=last week same span)
    var mtd=await fetchRange(iso(m1), mtdEnd);
    var lmtd=await fetchRange(iso(lm1), iso(lmSame));
    await ensureHist();

    var curDays=(wtd.cur&&wtd.cur.days)||[], prevDays=(wtd.prev&&wtd.prev.days)||[];
    var todayRow=curDays[curDays.length-1]||{net:0,gross:0,orders:0,channels:[]};
    var sameLastWk=(prevDays[prevDays.length-1]||{net:0}).net;
    var wtdNet=(wtd.cur&&wtd.cur.total.net)||0, lastWtdNet=(wtd.prev&&wtd.prev.total.net)||0;
    var mtdNet=(mtd.cur&&mtd.cur.total.net)||0, lastMtdNet=(lmtd.cur&&lmtd.cur.total.net)||0;

    var net=todayRow.net, gross=todayRow.gross, orders=todayRow.orders, aov=orders?gross/orders:0;
    var dowName=WDFULL[(day.getDay()+6)%7];

    var html=modeSeg();
    html+=navBar(isToday?"Today":WD[(day.getDay()+6)%7]+", "+MON[day.getMonth()]+" "+day.getDate(),
                 isToday?("Live · "+MON[day.getMonth()]+" "+day.getDate()):"Daily sales", isToday);
    // hero
    html+='<div class="card" style="background:#14110e;border:0;padding:20px">'+
      '<div class="sl" style="color:#d6a456;letter-spacing:.07em">Net sales'+(isToday?' · live':'')+'</div>'+
      '<div class="disp" style="font-size:40px;font-weight:800;margin:3px 0;line-height:1.05">'+money2(net)+'</div>'+
      '<div style="color:#b7ad9c;font-size:13px">'+money(gross)+' gross · '+num(orders)+' orders · '+money2(aov)+' avg order</div></div>';
    // comparison tiles
    html+='<div class="cmp">'+
      cmpTile("vs last "+WD[(day.getDay()+6)%7], net, sameLastWk)+
      cmpTile("Week to date", wtdNet, lastWtdNet)+
      cmpTile("Month to date", mtdNet, lastMtdNet)+'</div>';
    // cumulative comparison line: this week vs last week (Mon..day)
    var aC=cumulative(curDays.map(function(x){return x.net;}), null);
    var bC=cumulative(prevDays.map(function(x){return x.net;}), null);
    var labs=curDays.map(function(x){return WD1[x.dow];});
    html+='<div class="card"><h2>This week vs last — running total</h2>'+
      svgDualLine(aC,bC,labs,"This week","Last week")+'</div>';
    // today's channel breakdown (always open)
    html+='<div class="card"><h2>'+(isToday?"Today":"That day")+' by channel</h2><div style="margin-top:2px">'+dayChannels(todayRow)+'</div></div>';

    // recent days (most recent first)
    if(histCache&&histCache.days){
      var recent=histCache.days.filter(function(x){return x.day<dk;}).slice(0,7);
      if(recent.length){
        html+='<div class="card" style="padding:14px 15px 6px"><h2 style="margin-bottom:4px">Recent days</h2></div>';
        recent.forEach(function(x){
          var isOpen=!!open[x.day];
          html+='<div class="day'+(isOpen?" open":"")+'" data-day="'+esc(x.day)+'">'+
            '<div class="dhead"><div class="dl"><span class="dd">'+esc(WD[(D(x.day).getDay()+6)%7]+" "+MON[D(x.day).getMonth()]+" "+D(x.day).getDate())+'</span>'+
              (x.final?'<span class="badge fin">final</span>':'<span class="badge est">pending</span>')+'</div>'+
            '<div class="dr"><div style="text-align:right"><b>'+money2(x.net)+'</b>'+(x.orders?'<div class="dgro">'+x.orders+' orders</div>':'')+'</div><span class="chev">▾</span></div></div>'+
            '<div class="body">'+dayChannels(x)+'</div></div>';
        });
      }
    }
    html+=actions("day");
    pane.innerHTML=html;
  }
  function cmpTile(label,cur,base){
    var p=pct(cur,base);
    var dl = p===null? '<span class="flatc">—</span>' : '<span class="'+(p>=0?"up":"down")+'">'+(p>=0?"▲":"▼")+" "+Math.abs(Math.round(p))+'%</span>';
    return '<div class="cmpc"><div class="cl">'+esc(label)+'</div><div class="cvv">'+money(cur)+'</div>'+
      '<div class="cb">vs '+money(base)+'</div><div class="cdl">'+dl+'</div></div>';
  }
  function dayChannels(x){
    var chs=(x.channels||[]), maxNet=chs.reduce(function(m,c){return Math.max(m,c.net);},0)||1, h="";
    chs.forEach(function(c){
      var col=COL[c.source]||"#888";
      if(!c.has){ h+='<div class="drow"><span class="dot" style="background:'+col+';opacity:.3"></span><div class="cinfo"><div class="cname" style="color:#6f675c">'+esc(c.label)+'</div><div class="cmeta">no data</div></div><div class="cvals"><div class="cnet" style="color:#6f675c">—</div></div></div>'; return; }
      var share=x.net?c.net/x.net*100:0, aov=c.orders?c.gross/c.orders:0;
      h+='<div class="drow"><span class="dot" style="background:'+col+'"></span>'+
        '<div class="cinfo"><div class="cname">'+esc(c.label)+'</div><div class="cmeta">'+(c.orders?c.orders+' orders · '+money2(aov)+'/order · ':'')+Math.round(share)+'% of day</div>'+
        '<div class="cbar"><div class="cbarf" style="width:'+Math.max(3,c.net/maxNet*100)+'%;background:'+col+'"></div></div></div>'+
        '<div class="cvals"><div class="cnet">'+money2(c.net)+'</div>'+(c.gross&&Math.round(c.gross)!==Math.round(c.net)?'<div class="cgro">'+money2(c.gross)+' gross</div>':'')+'</div></div>';
    });
    var dAov=x.orders?x.gross/x.orders:0;
    h+='<div class="dtot"><div class="tl">Total<small>'+(x.orders?x.orders+' orders · '+money2(dAov)+' avg':'')+'</small></div>'+
       '<div class="tv"><div class="tvn">'+money2(x.net)+'</div>'+(x.gross&&Math.round(x.gross)!==Math.round(x.net)?'<div class="cgro">'+money2(x.gross)+' gross</div>':'')+'</div></div>';
    return h;
  }

  // ---------- WEEKLY ----------
  async function renderWeek(){
    var mon=mondayOf(anchor), sun=addDays(mon,6);
    var fetchEnd=iso(sun)>TODAY?TODAY:iso(sun);
    var data=await fetchRange(iso(mon), fetchEnd);
    await ensureHist();
    var days=(data.cur&&data.cur.days)||[], tot=(data.cur&&data.cur.total)||{net:0,orders:0,active_days:0};
    var ptot=(data.prev&&data.prev.total)||{net:0,orders:0}, prevDays=(data.prev&&data.prev.days)||[];
    var isThis=mondayOf(D(TODAY)).getTime()===mon.getTime();
    var avg=tot.active_days?tot.net/tot.active_days:0;

    var html=modeSeg();
    var lab=MON[mon.getMonth()]+" "+mon.getDate()+" – "+(mon.getMonth()===sun.getMonth()?"":MON[sun.getMonth()]+" ")+sun.getDate();
    html+=navBar(lab, isThis?"This week · Mon–Sun":"Week · Mon–Sun", isThis);
    html+=strip([["Week net",money(tot.net),deltaHTML(tot.net,ptot.net)],["Orders",num(tot.orders),deltaHTML(tot.orders,ptot.orders)],["Avg / day",money(avg),""]]);

    // cumulative comparison line
    var cut=null; if(isThis){ for(var i=0;i<days.length;i++){ if(days[i].day===TODAY){ cut=i+1; break; } } }
    var aC=cumulative(days.map(function(x){return x.net;}), cut);
    var bC=cumulative(prevDays.map(function(x){return x.net;}), null);
    html+='<div class="card"><h2>This week vs last — running total</h2>'+svgDualLine(aC,bC,WD1,"This week","Last week")+'</div>';

    html+=channelMix(data);

    // days — MOST RECENT FIRST
    var best=null; days.forEach(function(x){ if(x.has&&(!best||x.net>best.net)) best=x; });
    html+='<div class="card" style="padding:14px 15px 6px"><h2 style="margin-bottom:4px">Day by day — newest first</h2></div>';
    days.slice().reverse().forEach(function(x){
      var isOpen=!!open[x.day];
      var badge=x.is_today?'<span class="badge live">live</span>':(x.has?'':'<span class="badge est">no data</span>');
      var star=(best&&x.day===best.day&&x.net>0)?' <span style="color:#f4c66a">★</span>':'';
      html+='<div class="day'+(isOpen?" open":"")+'" data-day="'+esc(x.day)+'">'+
        '<div class="dhead"><div class="dl"><span class="dd">'+esc(WD[x.dow]+" "+D(x.day).getDate())+star+'</span>'+badge+'</div>'+
        '<div class="dr"><div style="text-align:right"><b>'+money2(x.net)+'</b>'+(x.orders?'<div class="dgro">'+x.orders+' orders</div>':'')+'</div><span class="chev">▾</span></div></div>'+
        '<div class="body">'+dayChannels(x)+'</div></div>';
    });
    html+=actions("week");
    pane.innerHTML=html;
  }

  // ---------- MONTHLY ----------
  async function renderMonth(){
    var m1=new Date(anchor.getFullYear(),anchor.getMonth(),1,12);
    var mEnd=new Date(anchor.getFullYear(),anchor.getMonth()+1,0,12);
    var fetchEnd=iso(mEnd)>TODAY?TODAY:iso(mEnd);
    var data=await fetchRange(iso(m1), fetchEnd);
    // last month full for the comparison line
    var lm1=new Date(anchor.getFullYear(),anchor.getMonth()-1,1,12);
    var lmEnd=new Date(anchor.getFullYear(),anchor.getMonth(),0,12);
    var lmData=await fetchRange(iso(lm1), iso(lmEnd));
    await ensureHist();

    var days=(data.cur&&data.cur.days)||[], tot=(data.cur&&data.cur.total)||{net:0,orders:0,active_days:0};
    var lmDays=(lmData.cur&&lmData.cur.days)||[];
    var t=D(TODAY), isThis=(t.getMonth()===m1.getMonth()&&t.getFullYear()===m1.getFullYear());
    // same-span last month total (up to same day index)
    var spanLen=days.length, lmSpanNet=0; for(var i=0;i<spanLen&&i<lmDays.length;i++) lmSpanNet+=lmDays[i].net;
    var avg=tot.active_days?tot.net/tot.active_days:0;

    var html=modeSeg();
    html+=navBar(MONFULL[m1.getMonth()]+" "+m1.getFullYear(), isThis?"This month":"Full month", isThis);
    html+=strip([["Month net",money(tot.net),deltaHTML(tot.net,lmSpanNet)],["Orders",num(tot.orders),""],["Avg / day",money(avg),""]]);

    // cumulative this month vs last month (by day-of-month)
    var cut=null; if(isThis){ for(var k=0;k<days.length;k++){ if(days[k].day===TODAY){ cut=k+1; break; } } }
    var aC=cumulative(days.map(function(x){return x.net;}), cut);
    var bC=cumulative(lmDays.map(function(x){return x.net;}), null);
    var labs=[]; var L=Math.max(days.length,lmDays.length); for(var q=0;q<L;q++) labs.push(String(q+1));
    html+='<div class="card"><h2>This month vs last — running total</h2>'+svgDualLine(aC,bC,labs,MON[m1.getMonth()],MON[lm1.getMonth()])+
      '<div class="note" style="padding-top:8px">Same-span last month: <b style="color:#e7ddcd">'+money(lmSpanNet)+'</b> · '+deltaHTML(tot.net,lmSpanNet)+' so far.</div></div>';

    // busiest weekday (ranked horizontal, from 120-day history)
    if(histCache&&histCache.days){
      var sums=[0,0,0,0,0,0,0], cnts=[0,0,0,0,0,0,0];
      histCache.days.forEach(function(x){ if(x.net>0&&!x.is_today){ var wd=(D(x.day).getDay()+6)%7; sums[wd]+=x.net; cnts[wd]++; } });
      var avgs=sums.map(function(s,i){return cnts[i]?s/cnts[i]:0;});
      if(avgs.some(function(v){return v>0;})){
        var bi=0; for(var z=1;z<7;z++) if(avgs[z]>avgs[bi]) bi=z;
        var items=avgs.map(function(v,i){return {label:WD[i],v:v,hot:i===bi};});
        html+='<div class="card"><h2>When you\'re busiest · avg net by weekday</h2>'+rankedBars(items)+
          '<div class="note" style="padding-top:6px">Busiest: <b style="color:#e7ddcd">'+WDFULL[bi]+'</b>. Last ~17 weeks.</div></div>';
      }
    }

    html+=channelMix(data);

    // weeks — MOST RECENT FIRST, drill into week
    var wmap={};
    days.forEach(function(x){ var mk=iso(mondayOf(D(x.day))); (wmap[mk]=wmap[mk]||{mon:mk,net:0,orders:0,days:0}); wmap[mk].net+=x.net; wmap[mk].orders+=x.orders; if(x.has)wmap[mk].days++; });
    var weeks=Object.keys(wmap).sort().reverse().map(function(k){return wmap[k];});
    var wmax=weeks.reduce(function(m,w){return Math.max(m,w.net);},0)||1;
    html+='<div class="card" style="padding:14px 15px 6px"><h2 style="margin-bottom:4px">Weeks — newest first, tap to open</h2></div>';
    weeks.forEach(function(w){
      var wm=D(w.mon), ws=addDays(wm,6);
      var lab=MON[wm.getMonth()]+" "+wm.getDate()+" – "+(wm.getMonth()===ws.getMonth()?"":MON[ws.getMonth()]+" ")+ws.getDate();
      html+='<div class="wkrow" data-mon="'+esc(w.mon)+'"><div class="wkinfo"><div class="wkname">'+esc(lab)+'</div>'+
        '<div class="wkmeta">'+w.orders+' orders · '+w.days+' day'+(w.days===1?'':'s')+'</div>'+
        '<div class="wkbar"><div class="wkbarf" style="width:'+Math.max(3,w.net/wmax*100)+'%"></div></div></div>'+
        '<div class="wkvals"><b>'+money(w.net)+'</b><span class="wkchev">›</span></div></div>';
    });
    html+=actions("month");
    pane.innerHTML=html;
  }

  function strip(tiles){
    return '<div class="strip">'+tiles.map(function(t){
      return '<div class="stat"><div class="sv disp">'+t[1]+'</div><div class="sl">'+t[0]+'</div>'+(t[2]?'<div class="sd">'+t[2]+'</div>':'')+'</div>';
    }).join('')+'</div>';
  }
  function channelMix(data){
    var chans=(data.cur&&data.cur.channels)||[];
    var mixTot=chans.reduce(function(s,c){return s+Math.max(0,c.net);},0);
    if(mixTot<=0) return '';
    var pch={}; ((data.prev&&data.prev.channels)||[]).forEach(function(c){pch[c.source]=c.net;});
    var h='<div class="card"><h2>Channel mix</h2><div class="mix">';
    chans.slice().sort(function(a,b){return b.net-a.net;}).forEach(function(c){
      if(c.net<=0) return; var share=c.net/mixTot*100;
      h+='<div class="mrow"><div class="ml"><span class="mk"><span class="mdot" style="background:'+(COL[c.source]||"#888")+'"></span>'+esc(c.label)+'</span>'+
        '<span class="mv">'+money(c.net)+' · '+Math.round(share)+'%</span></div>'+
        '<div class="mtrack"><div class="mfill" style="width:'+Math.max(2,share)+'%;background:'+(COL[c.source]||"#888")+'"></div></div></div>';
    });
    return h+'</div></div>';
  }
  function actions(m){
    return '<button class="btn" id="mailDaily">✉ Email yesterday\'s sales report</button>'+
      '<button class="btn" id="mailWeekly">✉ Email last week\'s recap</button>'+
      '<div class="note">Today is live from your dashboards; past days lock once closed. '+
      (m==="month"?'Tap a week to open it, then a day for channels.':m==="week"?'Tap a day for the channel breakdown.':'Use ‹ › to move between days.')+'</div>';
  }

  function wireSales(){
    var ms=document.getElementById("modeseg");
    if(ms) ms.addEventListener("click",function(e){ var b=e.target.closest("button"); if(!b)return; var m=b.getAttribute("data-m"); if(m===mode)return;
      mode=m; open={}; if(m==="day") anchor=D(TODAY); load(); });
    var pv=document.getElementById("navPrev"), nx=document.getElementById("navNext");
    if(pv) pv.onclick=function(){ anchor=(mode==="day")?addDays(anchor,-1):(mode==="week")?addDays(anchor,-7):new Date(anchor.getFullYear(),anchor.getMonth()-1,15,12); open={}; load(); };
    if(nx) nx.onclick=function(){ if(nx.disabled)return; anchor=(mode==="day")?addDays(anchor,1):(mode==="week")?addDays(anchor,7):new Date(anchor.getFullYear(),anchor.getMonth()+1,15,12); open={}; load(); };
    [].forEach.call(pane.querySelectorAll(".dhead"),function(hd){ hd.onclick=function(){ var el=hd.parentNode, day=el.getAttribute("data-day"); open[day]=!open[day]; el.classList.toggle("open"); }; });
    [].forEach.call(pane.querySelectorAll(".wkrow"),function(w){ w.onclick=function(){ mode="week"; anchor=D(w.getAttribute("data-mon")); open={}; load(); window.scrollTo({top:0,behavior:"smooth"}); }; });
    var md=document.getElementById("mailDaily");
    if(md) md.onclick=async function(){ md.disabled=true; var o=md.textContent; md.textContent="Sending…";
      try{ var rr=await fetch("/api/sales/report_test?kind=daily",{method:"POST",credentials:"same-origin"}); var jj=await rr.json(); toast(jj.ok?("Sent report for "+jj.day):("Failed: "+(jj.msg||"error"))); }catch(e){ toast("Network error"); }
      md.disabled=false; md.textContent=o; };
    var mw=document.getElementById("mailWeekly");
    if(mw) mw.onclick=async function(){ mw.disabled=true; var o=mw.textContent; mw.textContent="Sending…";
      try{ var rr=await fetch("/api/sales/report_test?kind=weekly",{method:"POST",credentials:"same-origin"}); var jj=await rr.json(); toast(jj.ok?"Weekly recap sent":("Failed: "+(jj.msg||"error"))); }catch(e){ toast("Network error"); }
      mw.disabled=false; mw.textContent=o; };
  }

  // ---- Items tab (unchanged) ----
  var itemsPeriod="today", itemsLoaded=false;
  var ICHLAB={pos:"POS",doordash:"DoorDash",ubereats:"Uber",grubhub:"Grubhub"};
  async function loadItems(){
    var el=document.getElementById("pane-items"); if(!el) return;
    var head='<div class="seg" id="iseg">'+['today','week','month'].map(function(p){return '<button data-ip="'+p+'"'+(p===itemsPeriod?' class="on"':'')+'>'+(p==='today'?'Today':p==='week'?'This week':'This month')+'</button>';}).join('')+'</div>';
    var r;
    try{ r=await fetch("/api/items/summary?period="+itemsPeriod,{credentials:"same-origin"}); }
    catch(e){ el.innerHTML=head+'<div class="empty">Network error.</div>'; wireSeg(); return; }
    if(r.status===401){ location.href="/owner/login"; return; }
    if(!r.ok){ el.innerHTML=head+'<div class="empty">Couldn\'t load.</div>'; wireSeg(); return; }
    var d=await r.json(), items=d.items||[];
    var h=head;
    if(!items.length){ h+='<div class="empty">No item data yet for this period.<br>Items populate once the item feed runs.</div>'; el.innerHTML=h; wireSeg(); return; }
    var totalQ=items.reduce(function(s,x){return s+x.qty;},0);
    h+='<div class="card" style="padding:14px 15px 6px"><h2 style="margin-bottom:2px">Items sold · '+Math.round(totalQ).toLocaleString()+' total</h2></div>';
    items.forEach(function(it,i){
      var chips=Object.keys(it.by||{}).sort(function(a,b){return it.by[b]-it.by[a];}).map(function(k){return '<span class="ichip"><span class="idot" style="background:'+(COL[k]||"#888")+'"></span>'+ICHLAB[k]+' '+Math.round(it.by[k])+'</span>';}).join('');
      h+='<div class="irow"><div class="irank">'+(i+1)+'</div><div class="iinfo"><div class="iname">'+esc(it.item)+'</div>'+(chips?'<div class="ichips">'+chips+'</div>':'')+'</div><div class="iqty"><b>'+Math.round(it.qty)+'</b>'+(it.sales?'<small>'+money(it.sales)+'</small>':'')+'</div></div>';
    });
    el.innerHTML=h; wireSeg();
  }
  function wireSeg(){ var seg=document.getElementById("iseg"); if(!seg) return; seg.addEventListener("click",function(e){ var b=e.target.closest("button"); if(!b)return; itemsPeriod=b.getAttribute("data-ip"); loadItems(); }); }

  // tabs
  var finLoaded=false, frame=document.getElementById("finframe");
  window.addEventListener("message",function(ev){ if(ev.data&&ev.data.shFinH){ frame.style.height=(ev.data.shFinH+20)+"px"; } });
  document.getElementById("tabs").addEventListener("click",function(e){
    var b=e.target.closest("button"); if(!b) return; var p=b.getAttribute("data-p");
    [].forEach.call(this.querySelectorAll("button"),function(x){x.classList.toggle("on",x===b);});
    document.getElementById("pane-sales").classList.toggle("on",p==="sales");
    document.getElementById("pane-items").classList.toggle("on",p==="items");
    document.getElementById("pane-fin").classList.toggle("on",p==="fin");
    document.querySelector(".top .sub").textContent = p==="fin"?"Profit & loss — configure under settings":p==="items"?"What's selling across every channel":"Daily, weekly & monthly sales";
    if(p==="fin"&&!finLoaded){ finLoaded=true; frame.src="/finances?embed=1"; }
    if(p==="items"&&!itemsLoaded){ itemsLoaded=true; loadItems(); }
  });

  load();
  setInterval(function(){ if(mode==="day" && anchor && TODAY && iso(clampToday(anchor))===TODAY && document.getElementById("pane-sales").classList.contains("on")) load(); }, 60000);
})();
