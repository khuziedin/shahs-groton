(function () {
  var root = document.getElementById("root"), period = "today";
  function esc(s){return String(s==null?"":s).replace(/[&<>"]/g,function(c){return({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c];});}
  function money(n){var x=Math.round(n||0);return (x<0?"-$":"$")+Math.abs(x).toLocaleString();}
  function money2(n){return (n<0?"-$":"$")+Math.abs(n||0).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});}
  function pct(n){return (Math.round((n||0)*10)/10)+"%";}
  function ago(sec){if(!sec)return"";var s=Math.max(0,Math.floor(Date.now()/1000)-sec),h=Math.floor(s/3600),m=Math.floor((s%3600)/60),dd=Math.floor(h/24);return dd?(dd+"d ago"):h?(h+"h ago"):(m+"m ago");}
  function toast(m){var t=document.getElementById("toast");t.textContent=m;t.classList.add("show");clearTimeout(t._t);t._t=setTimeout(function(){t.classList.remove("show");},1800);}
  var CH={pos:"POS / in-store",doordash:"DoorDash",ubereats:"Uber Eats",grubhub:"Grubhub"};

  function delta(cur,prev,cost){
    if(prev==null) return "";
    if(!prev) return cur>0?'<span class="chip '+(cost?"down":"up")+'">new</span>':"";
    var p=Math.round((cur-prev)/Math.abs(prev)*100), good=cost?(p<0):(p>0);
    if(p===0) return '<span class="chip flat">even</span>';
    return '<span class="chip '+(good?"up":"down")+'">'+(p>0?"▲":"▼")+" "+Math.abs(p)+"%</span>";
  }
  function plrow(k,v,sub,cls){
    return '<div class="plrow '+(cls||"")+'"><div class="k">'+esc(k)+(sub?'<small>'+esc(sub)+'</small>':"")+'</div><div class="v">'+v+'</div></div>';
  }

  async function load(){
    var r;
    try{ r=await fetch("/api/finance/summary?period="+period,{credentials:"same-origin"}); }
    catch(e){ root.innerHTML='<div class="loading">Network error.</div>'; return; }
    if(r.status===401){ location.href="/owner/login"; return; }
    if(!r.ok){ root.innerHTML='<div class="loading">Couldn\'t load.</div>'; return; }
    render(await r.json());
  }

  function primeCard(d){
    if(!d.revenue) return "";
    var p=d.prime_pct, band=p<=60?"good":p<=65?"ok":"high",
        lbl=band==="good"?"Healthy":band==="ok"?"Watch it":"Too high",
        w=Math.min(100,p);
    return '<div class="card"><h2>Prime cost · food + labor</h2>'+
      '<div class="gauge"><div class="gfill '+band+'" style="width:'+w+'%"></div>'+
        '<div class="gmark" style="left:60%"></div><div class="gmark" style="left:65%"></div></div>'+
      '<div class="growrow"><div class="big disp '+(band==="high"?"neg":"pos")+'">'+pct(p)+'</div>'+
        '<div class="gnote"><b class="pill '+band+'">'+lbl+'</b><br>'+money(d.prime)+' of '+money(d.revenue)+' sales<br>'+
        '<span class="sub2">target under 60% · '+pct(d.food/d.revenue*100)+' food · '+pct(d.labor_pct)+' labor</span></div></div></div>';
  }

  function barsCard(d){
    if(!d.revenue||!d.costs||!d.costs.length) return "";
    var max=Math.max.apply(null,d.costs.map(function(c){return c.amount;})), h='<div class="card"><h2>Where the money goes · % of sales</h2>';
    d.costs.slice().sort(function(a,b){return b.amount-a.amount;}).forEach(function(c){
      var r=c.amount/d.revenue*100, big=(c.key==="delivery"||c.key==="processing"||c.key==="royalties");
      h+='<div class="bar"><div class="brow"><span class="bk">'+esc(c.label)+'</span>'+
         '<span class="bv">'+money(c.amount)+' · '+pct(r)+'</span></div>'+
         '<div class="btrack"><div class="bfill'+(big?" hot":"")+'" style="width:'+Math.min(100,c.amount/max*100)+'%"></div></div></div>';
    });
    h+='<div class="note" style="text-align:left;margin-top:8px">Highlighted bars are third-party costs eating into each sale.</div></div>';
    return h;
  }

  function txnsCard(d){
    if(!d.txns||!d.txns.length) return "";
    var h='<div class="card"><h2>Live transactions · '+money(d.txn_total)+'</h2>';
    d.txns.forEach(function(t){
      var inc=t.kind==="income";
      h+='<div class="txn"><div class="tx-l"><span class="tx-p">'+esc(t.payee||t.category)+'</span>'+
         '<span class="tx-m">'+esc(t.category)+(t.account?(' · '+esc(t.account)):"")+' · '+esc(t.day.slice(5))+'</span></div>'+
         '<div class="tx-a '+(inc?"pos":"")+'">'+(inc?"+":"−")+money(t.amount).replace("-","")+'</div></div>';
    });
    h+='<div class="note" style="text-align:left;margin-top:8px">Auto-read from your vendor emails (Restaurant Depot, PFG, utilities…) and categorized. Food &amp; COGS above uses these real receipts when present.</div></div>';
    return h;
  }

  function driverLine(d){
    if(!d.revenue) return "";
    var msgs=[];
    if(d.profit>=0) msgs.push("Making <b>"+money(d.profit)+"</b> ("+pct(d.margin)+" margin) after all costs.");
    else msgs.push("Losing <b>"+money(-d.profit)+"</b> — sales aren't covering costs this "+(period==="today"?"day":period==="week"?"week":"month")+".");
    var third=(d.royalties||0)+(d.processing||0)+(d.delivery_fees||0);
    if(third&&d.revenue) msgs.push("Third-party (royalties, processing, delivery) takes <b>"+money(third)+"</b> ("+pct(third/d.revenue*100)+") off the top.");
    if(d.prime_pct>65) msgs.push("Prime cost is high at "+pct(d.prime_pct)+" — trim food waste or labor hours to move the needle most.");
    if(d.breakeven_daily) msgs.push("You break even around <b>"+money(d.breakeven_daily)+"/day</b> in sales.");
    return '<div class="card insight"><h2>What\'s driving it</h2><p>'+msgs.join(" ")+'</p></div>';
  }

  function reconCard(d){
    var q=d.recon; if(!q) return "";
    var cogs=(q.categories||[]).filter(function(c){return c.kind==="cogs";}),
        exp=(q.categories||[]).filter(function(c){return c.kind==="expense";}),
        pcls=q.net>=0?"pos":"neg", h='<div class="card recon"><h2>Last month · reconciled from QuickBooks</h2>';
    h+='<div class="rhead"><div class="rlbl">'+esc(q.label||"")+(q.period?'<br><span class="sub2">'+esc(q.period)+'</span>':"")+'</div>'+
       '<div class="big disp '+pcls+'" style="font-size:30px">'+money(q.net)+'</div></div>';
    h+=plrow("Revenue",money(q.income),"");
    cogs.forEach(function(c){ h+=plrow(c.group,"− "+money(c.amount),"cost of goods","minus"); });
    h+='<div class="plrow" style="border-top:1px solid #3a342c"><div class="k"><b>Gross profit</b></div><div class="v">'+money(q.gross_profit)+'</div></div>';
    exp.forEach(function(c){ h+=plrow(c.group,"− "+money(c.amount),"","minus"); });
    h+='<div class="plrow total"><div class="k">Net income</div><div class="v '+pcls+'">'+money(q.net)+(q.income?(" · "+q.margin+"%"):"")+'</div></div>';
    h+='<div class="note" style="text-align:left;margin-top:8px">Official actuals'+(q.updated?(" · synced "+ago(q.updated)):"")+'. Your live tabs above estimate the current period until it reconciles here.</div></div>';
    return h;
  }

  function settingsCard(d){
    var h='<div class="card"><h2>Assumptions · tune your estimates</h2>';
    h+='<div class="sgrp">Variable costs — % of sales</div>';
    (d.ratio_items||[]).forEach(function(r){
      h+='<div class="editrow"><div class="k">'+esc(r.label)+'<small>'+(r.basis==="pos_sales"?"of POS sales":"of total sales")+'</small></div>'+
         '<div class="ival"><input data-ratio="'+esc(r.key)+'" type="number" step="0.1" inputmode="decimal" value="'+r.pct+'"><span class="iu">%</span></div></div>';
    });
    h+='<div class="sgrp">Fixed costs — per month</div>';
    (d.fixed_items||[]).forEach(function(r){
      h+='<div class="editrow'+(r.active?"":" off")+'"><div class="k"><label class="tgl"><input type="checkbox" data-fx="'+esc(r.key)+'" '+(r.active?"checked":"")+'><span></span></label>'+esc(r.label)+(r.kind==="noncash"?'<small>non-cash</small>':"")+'</div>'+
         '<div class="ival"><span class="iu">$</span><input data-fxm="'+esc(r.key)+'" type="number" step="1" inputmode="decimal" value="'+r.monthly+'"></div></div>';
    });
    h+='<div class="note" style="text-align:left;margin-top:8px">Saves automatically. These calibrate the live estimate; month-end reconciliation retunes them from your real QuickBooks numbers.</div></div>';
    return h;
  }

  function render(d){
    var pcls=d.profit>=0?"pos":"neg", html="";
    var plabel=period==="today"?"today":period==="week"?"this week":"this month";
    html+='<div class="card hero"><div class="lbl">'+esc(d.label)+' · net profit</div>'+
      '<div class="big disp '+pcls+'">'+money(d.profit)+'</div>'+
      '<div class="mg">'+(d.revenue?(d.margin+"% margin · "+money(d.revenue)+" sales "):"no sales yet ")+delta(d.profit,d.prev&&d.prev.profit)+'</div>'+
      (d.noncash?'<div class="sub2" style="margin-top:4px">'+money(d.book_profit)+' after '+money(d.noncash)+' depreciation (on paper)</div>':"")+'</div>';

    html+=primeCard(d);

    html+='<div class="card"><h2>Profit &amp; loss · live</h2>';
    html+=plrow("Revenue", money(d.revenue), period==="today"?"so far today":"period to date");
    (d.channels||[]).forEach(function(c){ if(c.net) html+=plrow(CH[c.source]||c.source, money(c.net), "", "sub"); });
    (d.costs||[]).forEach(function(c){ html+=plrow(c.label, "− "+money(c.amount), c.note, "minus"); });
    html+='<div class="plrow total"><div class="k">Net profit</div><div class="v '+pcls+'">'+money(d.profit)+(d.revenue?(" · "+d.margin+"%"):"")+'</div></div></div>';

    html+='<div class="card" id="saleshist"><h2>Daily sales history</h2><div class="loading" style="padding:18px 0">Loading…</div></div>';

    html+=barsCard(d);
    html+=driverLine(d);
    html+=txnsCard(d);

    if(d.projection){
      var bk=d.projection.breakeven;
      html+='<div class="card"><h2>On pace for the '+(period==="week"?"week":"month")+'</h2>'+
        '<div class="row"><div class="k">Projected sales</div><div class="v">'+money(d.projection.revenue)+'</div></div>'+
        '<div class="row"><div class="k">Projected net profit</div><div class="v '+(d.projection.profit>=0?"pos":"neg")+'">'+money(d.projection.profit)+'</div></div>'+
        (bk?'<div class="row"><div class="k">Fixed costs to cover</div><div class="v">'+money(bk)+'</div></div>':"")+
        '<div class="note" style="text-align:left;margin-top:6px">From '+d.days+" of "+d.total_days+' days.</div></div>';
    }

    if(d.prev){
      var pl=period==="today"?"yesterday":(period==="week"?"last week (same days)":"last month (same days)");
      html+='<div class="card"><h2>vs '+pl+'</h2>'+
        '<div class="row"><div class="k">Sales</div><div class="v">'+money(d.prev.revenue)+' → '+money(d.revenue)+' '+delta(d.revenue,d.prev.revenue)+'</div></div>'+
        '<div class="row"><div class="k">Labor</div><div class="v">'+money(d.prev.labor)+' → '+money(d.labor)+' '+delta(d.labor,d.prev.labor,true)+'</div></div>'+
        '<div class="row"><div class="k">Net profit</div><div class="v">'+money(d.prev.profit)+' → '+money(d.profit)+' '+delta(d.profit,d.prev.profit)+'</div></div></div>';
    }

    html+=reconCard(d);
    html+=settingsCard(d);

    if(d.wages_placeholder) html+='<div class="note">Labor uses placeholder wages — set real rates in Console → Team for exact numbers.</div>';
    html+='<div class="note" style="margin-top:2px">Updated '+new Date().toLocaleTimeString([],{hour:"numeric",minute:"2-digit"})+' · auto-refreshes</div>';

    root.innerHTML=html;
    wire();
    loadHistory();
  }

  function fmtDay(s){
    try{ var p=String(s).split("-"); var dt=new Date(+p[0],+p[1]-1,+p[2]);
      return dt.toLocaleDateString([],{weekday:"short",month:"short",day:"numeric"}); }
    catch(e){ return s; }
  }

  async function loadHistory(){
    var el=document.getElementById("saleshist"); if(!el) return;
    var r;
    try{ r=await fetch("/api/sales/history?days=120",{credentials:"same-origin"}); }
    catch(e){ el.innerHTML='<h2>Daily sales history</h2><div class="note" style="text-align:left">Couldn\'t load.</div>'; return; }
    if(!r.ok){ el.innerHTML='<h2>Daily sales history</h2><div class="note" style="text-align:left">Couldn\'t load.</div>'; return; }
    var d=await r.json(), days=(d&&d.days)||[];
    var h='<h2>Daily sales history</h2>';
    if(!days.length){
      h+='<div class="note" style="text-align:left">No sales recorded yet. Once the live feed is running, every day shows here and stays locked in.</div>';
    } else {
      days.forEach(function(x){
        var badge = x.is_today ? '<span class="chip flat">live</span>'
                  : (x.final ? '' : '<span class="chip flat">pending</span>');
        var chips = (x.channels||[]).filter(function(c){return c.has;}).map(function(c){
          return esc(c.label)+' '+money(c.net);
        }).join(" · ");
        h+='<div class="plrow"><div class="k">'+fmtDay(x.day)+' '+badge+
           (chips?'<small>'+chips+'</small>':'')+'</div>'+
           '<div class="v">'+money(x.net)+
           '<small style="display:block;color:#8a8072;font-size:11.5px;font-weight:500;text-align:right">'+money(x.gross)+' gross</small>'+
           '</div></div>';
      });
    }
    h+='<div style="margin-top:12px"><button id="mailSales" style="border:0;background:#2a241d;color:#e7ddcd;'+
       'font:700 13px \'IBM Plex Sans\',sans-serif;padding:9px 14px;border-radius:10px;cursor:pointer">'+
       '✉ Email yesterday\'s sales</button></div>';
    el.innerHTML=h;
    var b=document.getElementById("mailSales");
    if(b) b.onclick=async function(){
      b.disabled=true; var old=b.textContent; b.textContent="Sending…";
      try{ var rr=await fetch("/api/sales/report_test",{method:"POST",credentials:"same-origin"});
        var jj=await rr.json(); toast(jj.ok?("Sent test for "+jj.day):("Failed: "+(jj.msg||"error"))); }
      catch(e){ toast("Network error"); }
      b.disabled=false; b.textContent=old;
    };
  }

  function saveS(body,msg){
    fetch("/api/finance/settings",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)})
      .then(function(){toast(msg||"Saved");load();});
  }
  function wire(){
    Array.prototype.forEach.call(document.querySelectorAll("input[data-ratio]"),function(el){
      el.onchange=function(){saveS({ratio:el.getAttribute("data-ratio"),pct:el.value});};
    });
    Array.prototype.forEach.call(document.querySelectorAll("input[data-fxm]"),function(el){
      el.onchange=function(){saveS({fixed:el.getAttribute("data-fxm"),monthly:el.value});};
    });
    Array.prototype.forEach.call(document.querySelectorAll("input[data-fx]"),function(el){
      el.onchange=function(){saveS({fixed:el.getAttribute("data-fx"),active:el.checked},el.checked?"On":"Off");};
    });
  }

  document.getElementById("tabs").addEventListener("click",function(e){
    var b=e.target.closest("button"); if(!b) return;
    period=b.getAttribute("data-p");
    Array.prototype.forEach.call(this.querySelectorAll("button"),function(x){x.classList.toggle("on",x===b);});
    root.innerHTML='<div class="loading">Loading…</div>'; load();
  });
  load();
  setInterval(function(){ if(!document.hidden) load(); },30000);  // pause polling while backgrounded
})();
