(function () {
  var root = document.getElementById('root');

  function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'})[c];});}
  function r2(n){return Math.round((n||0)*100)/100;}
  function money(n){return '$'+(Math.round((n||0)*100)/100).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});}
  function money0(n){return '$'+Math.round(n||0).toLocaleString();}
  function clock(sec){return new Date(sec*1000).toLocaleTimeString([],{hour:'numeric',minute:'2-digit'});}
  function ago(sec){var s=Math.max(0,Math.floor(Date.now()/1000)-sec),h=Math.floor(s/3600),m=Math.floor((s%3600)/60);return h?(h+'h '+m+'m'):(m+'m');}

  function initials(name){
    var p=String(name||'').trim().split(/\s+/);
    return ((p[0]||'')[0]||'').toUpperCase()+((p[1]||'')[0]||'').toUpperCase();
  }
  var AVC=['#8a5a2b','#2f6d4f','#6d4a8a','#8a2f4a','#2f5d8a','#8a7a2f','#4a6d2f'];
  function avatar(ev,size){
    var cls='av'; var st=size?('style="width:'+size+'px;height:'+size+'px;font-size:'+Math.round(size*0.38)+'px"'):'';
    if(ev.photo) return '<img class="'+cls+'" '+st+' src="/data/photos/'+encodeURIComponent(ev.photo)+'" alt="">';
    var c=AVC[(String(ev.name||'').length)%AVC.length];
    return '<div class="'+cls+'" '+st+' style="'+(size?('width:'+size+'px;height:'+size+'px;font-size:'+Math.round(size*0.38)+'px;'):'')+'background:'+c+'">'+esc(initials(ev.name))+'</div>';
  }

  // Clickable row → employee detail screen (only when we have an id).
  function emp(id){ return id? ' onclick="location.href=\'/employee?id='+id+'\'" style="cursor:pointer"' : ''; }

  function greeting(){
    var h=new Date().getHours();
    return h<12?'Good morning':h<17?'Good afternoon':h<21?'Good evening':'Working late';
  }

  async function load(){
    // Fire all three requests at once so the phone waits for ONE round-trip, not
    // three in series (this was the main cause of the slow load over the funnel).
    var dP=fetch('/api/admin/dashboard',{credentials:'same-origin'});
    var sP=fetch('/api/sales/live',{credentials:'same-origin'}).catch(function(){return null;});
    var wP=fetch('/api/admin/watcher',{credentials:'same-origin'}).catch(function(){return null;});
    var r;
    try{ r=await dP; }
    catch(e){ root.innerHTML='<div class="loading">Network error. <a style="color:#b06d10" href="/owner">Retry</a></div>'; return; }
    if(r.status===401){ location.href='/owner/login'; return; }
    if(!r.ok){ root.innerHTML='<div class="loading">Couldn\'t load ('+r.status+').</div>'; return; }
    var sres=await sP;
    var sales=(sres&&sres.ok)? await sres.json().catch(function(){return null;}) : null;
    var wres=await wP;
    var watcher=(wres&&wres.ok)? await wres.json().catch(function(){return null;}) : null;
    render(await r.json(), sales, watcher);
  }

  var CHL={pos:"POS",doordash:"DoorDash",ubereats:"Uber Eats",grubhub:"Grubhub"};
  function attentionCard(w, sales){
    var items=[];
    if(w && w.last_seen){   // only speak to feed health once the laptop has ever checked in
      if(!w.online) items.push({t:"Live sales feed is offline",s:"The shop laptop isn’t reporting in.",href:"/admin"});
      var ch=(w.status&&w.status.channels)||{};
      Object.keys(ch).forEach(function(k){ if(ch[k] && ch[k].needs_login) items.push({t:(CHL[k]||k)+" needs re-login",s:"Sign in on the laptop — or remotely from your phone.",href:"/admin"}); });
      var rp=(w.status&&w.status.reports)||null;
      if(rp){
        if(rp.email_configured===false) items.push({t:"Reports can’t email",s:"Email isn’t set up on the laptop — run ADD-EMAIL.bat there.",href:"/admin#reports"});
        else if(rp.last_err && (rp.last_err_at||0) > (rp.last_ok||0)) items.push({t:"A report failed to send",s:String(rp.last_err).slice(0,80)+" — laptop is retrying.",href:"/admin#reports"});
      }
    }
    if(sales){
      var ra=sales.total_ref_amt||0, rn=sales.total_ref_n||0;
      if(ra>0) items.push({t:money(ra)+" refunded today",s:rn+(rn==1?" refund":" refunds")+" across channels.",href:"/sales"});
    }
    if(!items.length) return '';
    var h='<div class="card attn"><h2>Needs attention</h2>';
    items.forEach(function(it){
      h+='<div class="attnrow" onclick="location.href=\''+it.href+'\'"><span class="adot"></span>'+
         '<div class="atxt"><b>'+esc(it.t)+'</b><span>'+esc(it.s)+'</span></div><span class="chev">›</span></div>';
    });
    h+='</div>';
    return h;
  }

  function salesCard(s){
    if(!s || !s.enabled) return '';
    var any = (s.channels||[]).some(function(c){return c.net!=null;});
    var COL={pos:"#e0a33a",doordash:"#e24536",ubereats:"#3fbf6f",grubhub:"#f0632f"};
    var h='<div class="card" onclick="location.href=\'/sales\'" style="cursor:pointer">'+
      '<h2><span class="live"></span>Today’s sales<span style="float:right;color:#b06d10;font-weight:700">All ›</span></h2>';
    if(!any){
      h+='<div class="empty">Live feed isn’t connected yet. Keep your POS + DoorDash + Uber Eats + Grubhub dashboards open on the laptop and run the one-time feeder setup.</div></div>';
      return h;
    }
    // hero total
    h+='<div style="margin:2px 0 13px"><div style="font:800 34px/1 system-ui,-apple-system,sans-serif;color:#58c27d;letter-spacing:-.01em">'+money(s.total_net)+'</div>'+
       '<div style="font-size:12px;color:#8a8072;margin-top:5px">net today · '+money0(s.total_gross||0)+' gross'+
       (s.total_orders?(' · '+s.total_orders+(s.total_orders==1?' order':' orders')):'')+'</div></div>';
    // channel mix bar
    var tot=0; (s.channels||[]).forEach(function(c){ if(c.net>0) tot+=c.net; }); tot=tot||1;
    var bar='<div style="display:flex;height:7px;border-radius:999px;overflow:hidden;margin-bottom:14px;background:#241f18">';
    (s.channels||[]).forEach(function(c){ if(c.net>0) bar+='<div style="width:'+(c.net/tot*100)+'%;background:'+(COL[c.source]||"#888")+'"></div>'; });
    h+=bar+'</div>';
    // channel rows
    var rows=(s.channels||[]);
    rows.forEach(function(c,i){
      var val = c.net!=null ? money(c.net) : '<span style="color:#8a8072">—</span>';
      var tail;
      if(c.net!=null){
        var parts=[];
        if(c.gross && Math.round(c.gross)!=Math.round(c.net)) parts.push(money0(c.gross)+' gross');
        if(c.orders) parts.push(c.orders+(c.orders==1?' order':' orders'));
        tail = parts.length ? (parts.join(' · ')+' · '+ago(c.updated)) : ('updated '+ago(c.updated));
      } else tail='waiting…';
      var bb = i<rows.length-1 ? 'border-bottom:1px solid #241f18;' : '';
      h+='<div style="display:flex;align-items:center;justify-content:space-between;padding:10px 0;'+bb+'">'+
         '<div style="display:flex;align-items:center;gap:10px;font-weight:700;font-size:15px"><span style="width:9px;height:9px;border-radius:50%;background:'+(COL[c.source]||"#888")+';flex:none"></span>'+esc(c.label)+'</div>'+
         '<div style="text-align:right"><div style="color:#f4efe7;font-weight:700;font-size:15.5px;font-variant-numeric:tabular-nums">'+val+'</div>'+
         '<div style="font-size:11px;color:#8a8072;margin-top:1px">'+tail+'</div></div></div>';
    });
    h+='</div>';
    return h;
  }

  function render(d, sales, watcher){
    document.getElementById('greet').textContent=greeting();
    try{ document.getElementById('store').textContent=d.store||"Shah's Halal — Groton"; }catch(e){}

    var on=d.on_now||[], rows=d.rows||[], tot=d.totals||{}, warn=d.ot_warnings||[], recent=d.recent||[];
    var html='';
    html+=attentionCard(watcher, sales);
    html+=salesCard(sales);

    html+='<div class="card hero"><h2><span class="live"></span>On the clock · '+on.length+'</h2>';
    if(!on.length) html+='<div class="empty">Nobody is clocked in right now.</div>';
    else on.forEach(function(p){
      html+='<div class="person"'+emp(p.id)+'>'+avatar(p)+
        '<div class="nm">'+esc(p.name)+'</div>'+
        '<div class="meta"><b style="color:#f4efe7">'+ago(p.since)+'</b><br>since '+clock(p.since)+'</div></div>';
    });
    html+='</div>';

    html+='<div class="tiles">'+
      tile(r2(d.today_hours)+'h','Hours today')+
      tile(money0(d.today_labor),'Labor today','green')+
      tile(r2(tot.hrs)+'h','Hours this week')+
      tile(money0(tot.pay),'Labor this week','green')+
      '</div>';
    if(d.wages_placeholder) html+='<div class="note">Labor $ are estimates — set real wages in Manager → Team for exact numbers.</div>';

    if(d.compare && (((d.compare.wtd||{}).labor>0)||((d.compare.wtd||{}).prev_labor>0)||((d.compare.today||{}).labor>0)||((d.compare.today||{}).prev_labor>0))){
      html+='<div class="card"><h2>Pace vs last week</h2>';
      html+=paceRow('This week so far', d.compare.wtd, 'at this point last week');
      html+=paceRow('Today so far', d.compare.today, 'same day last week');
      html+='</div>';
    }

    if(warn.length){
      html+='<div class="card"><h2>Overtime watch</h2>';
      warn.forEach(function(w){
        html+='<div class="row"'+emp(w.id)+'><div class="nm">'+esc(w.name)+'</div><div class="meta">'+r2(w.hrs)+'h'+
          (w.ot>0?'<span class="chip ot">'+r2(w.ot)+'h OT</span>':'<span class="chip ot">near 40</span>')+'</div></div>';
      });
      html+='</div>';
    }

    var worked=rows.filter(function(r){return r.hrs>0||r.open_now;}).sort(function(a,b){return b.hrs-a.hrs;});
    if(worked.length){
      html+='<div class="card"><h2>Hours by person · '+esc(d.week)+'</h2>';
      worked.forEach(function(r){
        html+='<div class="row"'+emp(r.id)+'><div class="nm">'+esc(r.name)+
          (r.open_now?'<span class="chip on">on now</span>':'')+
          (r.ot>0?'<span class="chip ot">'+r2(r.ot)+'h OT</span>':'')+
          '</div><div class="meta">'+r2(r.hrs)+'h · '+money(r.pay)+' ›</div></div>';
      });
      html+='</div>';
    }

    if(recent.length){
      html+='<div class="card"><h2>Recent activity</h2>';
      recent.forEach(function(ev){
        html+='<div class="feed"'+emp(ev.id)+'>'+avatar(ev,34)+
          '<div class="t">'+esc(ev.name)+' <span class="chip '+(ev.action==='in'?'in">clocked in':'out">clocked out')+'</span></div>'+
          '<div class="tm">'+clock(ev.ts)+'</div></div>';
      });
      html+='</div>';
    }

    html+='<div class="card"><h2>Shortcuts</h2><div class="links">'+
      '<a href="/kiosk">Clock in / out</a>'+
      '<a href="/admin#reports">Reports &amp; payroll</a>'+
      '<a href="/admin#team">Team</a>'+
      '<a href="/admin#photos">All photos</a>'+
      '</div></div>';

    html+='<div class="foot">Updated '+clock(Math.floor(Date.now()/1000))+' · auto-refreshes</div>';
    root.innerHTML=html;
  }

  function tile(n,l,cls){return '<div class="tile'+(cls?(' '+cls):'')+'"><div class="n">'+n+'</div><div class="l">'+l+'</div></div>';}

  function delta(cur,prev){
    if(!prev||prev<=0) return (cur>0?'<span class="chip up">new</span>':'');
    var pct=Math.round((cur-prev)/prev*100);
    if(pct===0) return '<span class="chip flat">even</span>';
    var up=pct>0;
    return '<span class="chip '+(up?'up':'down')+'">'+(up?'▲':'▼')+' '+Math.abs(pct)+'%</span>';
  }
  function paceRow(label,c,sub){
    return '<div class="row">'+
      '<div><div class="nm">'+label+'</div>'+
        '<div class="meta" style="text-align:left;margin-top:2px">'+r2(c.hours)+'h · '+sub+' '+money0(c.prev_labor)+'</div></div>'+
      '<div style="text-align:right;white-space:nowrap"><b style="font-size:17px">'+money0(c.labor)+'</b><br>'+delta(c.labor,c.prev_labor)+'</div>'+
    '</div>';
  }

  document.getElementById('refresh').addEventListener('click',function(){root.innerHTML='<div class="loading">Loading…</div>';load();});
  document.getElementById('logout').addEventListener('click',function(){location.href='/owner/logout';});
  load();
  setInterval(function(){ if(!document.hidden) load(); },30000);  // don't poll while backgrounded
  document.addEventListener('visibilitychange',function(){ if(!document.hidden) load(); });  // refresh on return
})();
