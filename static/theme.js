const root=document.documentElement;
const saved=localStorage.getItem('unswipe-theme');
if(saved)root.dataset.theme=saved;
document.querySelector('#theme').onclick=()=>{
 const dark=root.dataset.theme?root.dataset.theme==='dark':matchMedia('(prefers-color-scheme:dark)').matches;
 root.dataset.theme=dark?'light':'dark';
 localStorage.setItem('unswipe-theme',root.dataset.theme);
};

const interests = Array.from(document.querySelectorAll('input[name="interests"]'));
function updateInterests(){
  const count=interests.filter(el=>el.checked).length;
  const output=document.getElementById('interest-count');
  if(output)output.textContent=count+' / 10';
  interests.forEach(el=>{el.disabled=!el.checked&&count>=10;});
}
interests.forEach(el=>el.addEventListener('change',updateInterests));
updateInterests();
const images={'Ужин':'dinner','Настольные игры':'games','TTRPG':'dice','Совместные хобби':'hobbies'};
document.querySelectorAll('.meeting-card select[name="activity"]').forEach(el=>{
  const update=()=>{const image=el.closest('.meeting-card').querySelector('.meeting-art');if(image)image.src='/static/art/'+(images[el.value]||'hobbies')+'.svg';};
  el.addEventListener('change',update);update();
});
