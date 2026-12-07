/* Shared, dependency-free presentation helpers. Model content is always escaped. */
window.DemoUI=(()=>{
  const paths={grid:'<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',chat:'<path d="M21 11.5a8.5 8.5 0 0 1-8.5 8.5H4l-2 2V11.5a9.5 9.5 0 0 1 19 0Z"/><path d="M7 10h9M7 14h6"/>',box:'<path d="m12 3 9 5v9l-9 5-9-5V8l9-5Z"/><path d="m3 8 9 5 9-5M12 13v9M7 5.5l9 5"/>',receipt:'<path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3Z"/><path d="M9 7h6M9 11h6M9 15h4"/>',book:'<path d="M3 4h6a4 4 0 0 1 3 2 4 4 0 0 1 3-2h6v15h-6a4 4 0 0 0-3 2 4 4 0 0 0-3-2H3V4ZM12 6v15"/>',search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',arrow:'<path d="M5 12h14m-5-5 5 5-5 5"/>',check:'<path d="m5 12 4 4L19 6"/>',chevron:'<path d="m9 5 7 7-7 7"/>',down:'<path d="m6 9 6 6 6-6"/>',refresh:'<path d="M20 7v5h-5M4 17v-5h5M6 6a8 8 0 0 1 13 2M18 18A8 8 0 0 1 5 16"/>',copy:'<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 8V4a1 1 0 0 0-1-1H4a1 1 0 0 0-1 1v11a1 1 0 0 0 1 1h4"/>',clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',shield:'<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6l8-3Z"/><path d="m8 12 3 3 5-6"/>',external:'<path d="M14 3h7v7m0-7L10 14M10 3H4v17h17v-6"/>',settings:'<path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="3" fill="currentColor" stroke="none"/><circle cx="15" cy="17" r="3" fill="currentColor" stroke="none"/>',sparkles:'<path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5L12 3ZM20 2v4m-2-2h4"/>',user:'<circle cx="12" cy="8" r="4"/><path d="M5 21v-2a7 7 0 0 1 14 0v2"/>',send:'<path d="m3 11 18-8-8 18-3-8-7-2Zm7 2L21 3"/>',close:'<path d="m6 6 12 12M6 18 18 6"/>',warning:'<path d="m12 3 10 18H2L12 3Z"/><path d="M12 9v5M12 17h.01"/>',plus:'<path d="M12 4v16M4 12h16"/>',trash:'<path d="M4 7h16M9 7V3h6v4M6 7l1 14h10l1-14M10 11v6M14 11v6"/>',chart:'<path d="M4 3v18h17M9 15V9M14 15V5M19 15v-4"/>',headphones:'<path d="M4 14v-3a8 8 0 0 1 16 0v3M4 12h3v8H4a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2Zm16 0h-3v8h3a2 2 0 0 0 2-2v-4a2 2 0 0 0-2-2Z"/>',list:'<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>'};
  paths.help='<circle cx="12" cy="12" r="9"/><path d="M9 9a3 3 0 1 1 5 2c-1 1-2 1-2 3M12 17h.01"/>';
  const icon=(name,cls='')=>'<svg class="icon '+cls+'" viewBox="0 0 24 24" aria-hidden="true">'+(paths[name]||paths.box)+'</svg>';
  const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function icons(root=document){root.querySelectorAll('[data-icon]').forEach(n=>{n.innerHTML=icon(n.dataset.icon);n.removeAttribute('data-icon')})}
  function inline(value){return escape(value).replace(/`([^`]+)`/g,'<code>$1</code>').replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>').replace(/\[((?:POL|SVC|CAT)-\d{3})\]/g,'<button type="button" class="citation-link" data-clause="$1">$1</button>')}
  function markdown(text){
    const lines=String(text??'').replace(/\r/g,'').split('\n');let html='',list=null,code=false,codeLines=[];
    const close=()=>{if(list){html+='</'+list+'>';list=null}};
    for(let i=0;i<lines.length;i++){
      const line=lines[i].trim();
      if(line.startsWith('```')){close();if(code){html+='<pre>'+escape(codeLines.join('\n'))+'</pre>';codeLines=[]}code=!code;continue}
      if(code){codeLines.push(lines[i]);continue}
      if(!line){close();continue}
      if(line.startsWith('|')&&i+1<lines.length&&/^\s*\|[\s:|\-]+\|?\s*$/.test(lines[i+1])){
        close();const cells=l=>l.trim().replace(/^\||\|$/g,'').split('|').map(s=>s.trim());html+='<table><thead><tr>'+cells(line).map(s=>'<th>'+inline(s)+'</th>').join('')+'</tr></thead><tbody>';i++;
        while(i+1<lines.length&&lines[i+1].trim().startsWith('|')){i++;html+='<tr>'+cells(lines[i]).map(s=>'<td>'+inline(s)+'</td>').join('')+'</tr>'}html+='</tbody></table>';continue
      }
      const heading=line.match(/^#{1,6}\s+(.+)/);if(heading){close();html+='<h3>'+inline(heading[1])+'</h3>';continue}
      const li=line.match(/^(?:[-*]\s+|\d+[.、]\s+)(.+)/);if(li){const tag=/^\d/.test(line)?'ol':'ul';if(list!==tag){close();html+='<'+tag+'>';list=tag}html+='<li>'+inline(li[1])+'</li>';continue}
      close();if(line.startsWith('>'))html+='<blockquote>'+inline(line.replace(/^>\s*/,''))+'</blockquote>';else if(!/^[-*_]{3,}$/.test(line))html+='<p>'+inline(line)+'</p>'
    }
    close();if(codeLines.length)html+='<pre>'+escape(codeLines.join('\n'))+'</pre>';return html
  }
  async function api(path,options={}){
    const response=await fetch(path,{...options,headers:{'Content-Type':'application/json',...(options.headers||{})}});let body;
    try{body=await response.json()}catch{throw new Error('服务返回了无法识别的结果，请检查服务状态。')}
    if(!response.ok){let detail=body.error||body.detail||body.message||'请求失败';if(typeof detail!=='string')detail='请求参数不完整，请重新核对。';throw Object.assign(new Error(detail),{body,status:response.status})}return body
  }
  const post=(path,body)=>api(path,{method:'POST',body:JSON.stringify(body)});
  function toast(text,error=false){let box=document.getElementById('toasts');if(!box){box=document.createElement('div');box.id='toasts';box.className='toast-container';box.setAttribute('aria-live','polite');document.body.append(box)}const n=document.createElement('div');n.className='toast'+(error?' error':'');n.innerHTML=icon(error?'warning':'check')+'<span>'+escape(text)+'</span>';box.append(n);setTimeout(()=>n.remove(),5500)}
  async function copy(text){try{await navigator.clipboard.writeText(text);toast('已复制到剪贴板')}catch{toast('无法访问剪贴板，请选中完整内容复制。',true)}}
  const money=cents=>new Intl.NumberFormat('zh-CN',{style:'currency',currency:'CNY'}).format(Number(cents)/100);
  function date(value,withTime=false){if(!value)return'待核实';if(/^\d{4}-\d{2}-\d{2}$/.test(value))return value.replaceAll('-','.');const d=new Date(value);if(Number.isNaN(d.getTime()))return'待核实';return new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',...(withTime?{hour:'2-digit',minute:'2-digit',hour12:false}:{})}).format(d)}
  function empty(title,description,name='box',compact=false){return '<div class="empty-state'+(compact?' compact':'')+'"><div class="empty-icon">'+icon(name)+'</div><h3>'+escape(title)+'</h3><p>'+escape(description)+'</p></div>'}
  function busy(button,active,label='处理中…'){if(active){button.dataset.original=button.innerHTML;button.disabled=true;button.textContent=label}else{button.disabled=false;if(button.dataset.original)button.innerHTML=button.dataset.original}}
  function modal(title,body,footer='',wide=false){closeModal();const box=document.createElement('div');box.id='modal-root';box.className='modal-backdrop';box.innerHTML='<section class="modal'+(wide?' wide':'')+'" role="dialog" aria-modal="true" aria-labelledby="modal-title"><header class="modal-head"><h2 id="modal-title">'+escape(title)+'</h2><button class="icon-button" data-close-modal aria-label="关闭">'+icon('close')+'</button></header><div class="modal-body">'+body+'</div>'+(footer?'<footer class="modal-footer">'+footer+'</footer>':'')+'</section>';document.body.append(box);box.querySelector('[data-close-modal]').addEventListener('click',closeModal);box.addEventListener('click',e=>{if(e.target===box)closeModal()});box.querySelector('button,input')?.focus()}
  function closeModal(){document.getElementById('modal-root')?.remove()}
  document.addEventListener('keydown',e=>{if(e.key==='Escape')closeModal()});
  return{icon,icons,escape,markdown,api,post,toast,copy,money,date,empty,busy,modal,closeModal}
})();
