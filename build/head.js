(function(){var h=location.hash,r=document.documentElement,m,z,t;if(/^#ink\b/.test(h))try{localStorage.setItem('learn.mode','ink')}catch(e){r.className='ink'}try{m=localStorage.getItem('learn.mode');z=localStorage.getItem('learn.size');t=localStorage.getItem('learn.theme')}catch(e){}if(m)r.className=m;if(t)r.setAttribute('data-theme',t);if(z)r.style.setProperty('--size',z);r.classList.add('js');
document.addEventListener('click',function(e){var b=e.target.closest&&e.target.closest('[data-mode]'),v,u=location.pathname;if(!b)return;v=b.getAttribute('data-mode');try{v?localStorage.setItem('learn.mode',v):localStorage.removeItem('learn.mode')}catch(x){if(v)u+='#'+v}history.replaceState(null,'',u);location.reload()});
function fail(s){document.querySelectorAll('.needs-js').forEach(function(n){n.textContent='页面脚本没有运行（'+s+'），请刷新重试。'})}
addEventListener('error',function(e){if(e.target===window||e.target.tagName==='SCRIPT')fail(e.message||'加载失败')},true);
addEventListener('unhandledrejection',function(e){fail(String(e.reason&&e.reason.message||e.reason))});
addEventListener('load',function(){setTimeout(function(){fail('没有响应')},30000)})})()
