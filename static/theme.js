const root=document.documentElement;
const saved=localStorage.getItem('unswipe-theme');
if(saved)root.dataset.theme=saved;
document.querySelector('#theme').onclick=()=>{
 const dark=root.dataset.theme?root.dataset.theme==='dark':matchMedia('(prefers-color-scheme:dark)').matches;
 root.dataset.theme=dark?'light':'dark';
 localStorage.setItem('unswipe-theme',root.dataset.theme);
};
