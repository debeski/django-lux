// Checkboxes and switches look the same after a click as they do once focus leaves:
// no highlight, the state colour stays, and the tick or knob stays. Tab still shows
// where the keyboard is. The stylesheets load in the order base.html gives them.

import {test} from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../dlux/static');
const themes=fs.readdirSync(path.join(root,'dlux/themes/css')).filter(f=>f.endsWith('.css')&&f!=='previews.css').map(f=>f.slice(0,-4));
const server=http.createServer((req,res)=>{
 const file=path.join(root,decodeURIComponent(req.url));
 if(!file.startsWith(root)||!fs.existsSync(file)){res.writeHead(404).end();return;}
 res.setHeader('Content-Type','text/css');res.end(fs.readFileSync(file));
});
const box=(id,control='')=>`<input class="form-check-input ${control}" type="checkbox" id="${id}"><label class="form-check-label" for="${id}">x</label>`;
const shells={
 // The sign-in, sign-up and two-factor pages.
 auth:{late:['dlux/auth/css/login.css'],controls:['consent','trust'],
  body:`<div class="page"><div class="container"><div class="right"><div class="form-check dlux-auth-consent">${box('consent')}</div><div class="form-check dlux-twofa-trust-field">${box('trust')}</div></div></div></div>`},
 staff:{late:['dlux/forms/css/form_fields.css'],controls:['plain','switch','formbox','formswitch','setting'],
  body:`<div class="form-check">${box('plain')}</div><div class="form-check form-switch">${box('switch')}</div>`
   +`<form class="dlux-form"><div class="form-check">${box('formbox')}</div><div class="form-check form-switch">${box('formswitch')}</div>`
   +`<div class="dlux-settings-toggle-field__control form-switch">${box('setting','dlux-settings-toggle-field__input')}</div></form>`},
};
const early=['bootstrap/bootstrap.min.css','dlux/base/css/main.css','dlux/base/css/buttons.css','dlux/helpers/toggle/css/main.css'];
function contrast(a,b){
 const lum=s=>{const c=s.match(/[\d.]+/g).slice(0,3).map(Number).map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;});return c[0]*.2126+c[1]*.7152+c[2]*.0722;};
 const x=lum(a),y=lum(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05);
}
const look=n=>{const s=getComputedStyle(n);return {fill:s.backgroundColor,mark:s.backgroundImage,border:s.borderTopColor,shadow:s.boxShadow,tick:getComputedStyle(n,'::before').maskImage,ink:getComputedStyle(n,'::before').backgroundColor,outline:s.outlineStyle==='none'?'none':`${s.outlineStyle} ${s.outlineWidth} ${s.outlineColor}`};};

test('A clicked checkbox or switch keeps its look while it has focus, in every theme',async()=>{
 await new Promise(r=>server.listen(0,'127.0.0.1',r));const browser=await chromium.launch();
 const base='http://127.0.0.1:'+server.address().port,failures=[];
 const run=async(theme)=>{
  for(const [shell,{late,controls,body}] of Object.entries(shells)){
   const page=await browser.newPage();
   await page.setContent(`<html class="theme-${theme}"><head>${[...early,`dlux/themes/css/${theme}.css`,...late].map(p=>`<link rel="stylesheet" href="${base}/${p}">`).join('')}</head><body><button id="start">s</button>${body}<p id="away">away</p></body></html>`);
   await page.waitForLoadState('networkidle');
   await page.addStyleTag({content:'*,*::before,*::after{transition:none!important;animation:none!important}'});
   for(const id of controls){
    const control=page.locator('#'+id),fail=(reason,extra)=>failures.push({theme,shell,id,reason,...extra});
    const rest={};
    for(const state of ['on','off']){
     await control.click();
     await page.mouse.move(0,0);
     const focused=await control.evaluate(look);
     assert.equal(await control.evaluate(n=>n===document.activeElement),true);
     await control.evaluate(n=>n.blur());
     rest[state]=await control.evaluate(look);
     const changed=Object.keys(focused).filter(k=>focused[k]!==rest[state][k]);
     if(changed.length)fail('focus changes the look',{state,changed,focused,rest:rest[state]});
    }
    if(rest.on.fill===rest.off.fill)fail('on and off have the same fill',{fill:rest.on.fill});
    if(id==='consent'){
     const ratio=contrast(rest.on.ink,rest.on.fill);
     if(!rest.on.tick.includes('svg')||ratio<3)fail('no visible tick when on',{ratio,tick:rest.on.tick.slice(0,30)});
    }else if(id!=='trust'&&!rest.on.mark.includes('svg'))fail('no tick or knob when on',{mark:rest.on.mark});
    if(id!=='setting'){
     await control.evaluate(n=>{const b=document.createElement('button');b.id='before';n.before(b);b.focus();});
     await page.keyboard.press('Tab');
     const tabbed=await control.evaluate(look);
     assert.equal(await control.evaluate(n=>n===document.activeElement),true);
     if(tabbed.shadow===rest.off.shadow&&tabbed.outline===rest.off.outline)fail('Tab shows no highlight',{});
     await page.evaluate(()=>document.getElementById('before').remove());
    }
   }
   await page.close();
  }
 };
 try{ await Promise.all(themes.map(run)); }
 finally{await browser.close();await new Promise(r=>server.close(r));}
 assert.deepEqual(failures,[],failures.map(f=>JSON.stringify(f)).join('\n'));
});
