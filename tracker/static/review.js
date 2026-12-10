/* Review queue: keyboard-driven accept / reject, plus rerank and export. */
const cards = [...document.querySelectorAll('.card')];
let filter = 'pending', cursor = 0;

function counts(){
  const c = {accept:0, reject:0, pending:0};
  cards.forEach(k=>{ const l = k.dataset.label; c[l === 'accept' || l === 'reject' ? l : 'pending']++; });
  document.getElementById('n-pending').textContent = c.pending;
  document.getElementById('n-accept').textContent  = c.accept;
  document.getElementById('n-reject').textContent  = c.reject;
  document.getElementById('counts').textContent =
    `✓ ${c.accept}  ✗ ${c.reject}  待确认 ${c.pending}`;
}

function visible(){ return cards.filter(k=>!k.classList.contains('hidden')); }

function applyFilter(){
  cards.forEach(k=>{
    const l = k.dataset.label || 'pending';
    k.classList.toggle('hidden', filter !== 'all' && l !== filter);
  });
  cursor = 0; paintCursor(false);
  counts();
}

function paintCursor(scroll = true){
  cards.forEach(k=>k.classList.remove('cursor'));
  const v = visible();
  if(!v.length) return;
  cursor = Math.max(0, Math.min(cursor, v.length - 1));
  v[cursor].classList.add('cursor');
  if(scroll) v[cursor].scrollIntoView({block:'center', behavior:'smooth'});
}

async function label(card, value){
  // A tombstone is not a queue decision: it was deleted from the library, the
  // deletion travels to the other machine, and the server refuses to clear it.
  // Guarded here rather than only in CSS, because the keyboard shortcuts below
  // do not go through the (pointer-events:none) buttons.
  if(card.dataset.dropped === '1'){
    toast('这篇已从论文库删除（墓碑），按「已拒绝」处理。要恢复请在论文库页面操作。');
    return;
  }
  const note = card.querySelector('.acts input').value;
  try{
    await postJSON('/api/label', {arxiv_id: card.dataset.id, label: value, note});
    card.dataset.label = value || '';
    card.querySelector('.b-ok').dataset.on = value === 'accept' ? 1 : 0;
    card.querySelector('.b-no').dataset.on = value === 'reject' ? 1 : 0;
    counts();
    if(filter !== 'all' && value !== filter){
      const at = visible().indexOf(card);
      card.classList.add('hidden');
      cursor = Math.min(at, visible().length - 1);
      paintCursor();
    }
  }catch(e){ toast('保存失败：' + e.message); }
}

cards.forEach(card=>{
  card.querySelector('.b-ok').onclick =
    () => label(card, card.dataset.label === 'accept' ? null : 'accept');
  card.querySelector('.b-no').onclick =
    () => label(card, card.dataset.label === 'reject' ? null : 'reject');
  card.querySelector('.abs').onclick = e => e.currentTarget.classList.toggle('open');
  card.addEventListener('click', () => {
    const at = visible().indexOf(card);
    if(at >= 0){ cursor = at; paintCursor(false); }
  });
});

document.querySelectorAll('.tab[data-f]').forEach(t=>{
  t.onclick = () => {
    document.querySelectorAll('.tab[data-f]').forEach(x=>x.classList.remove('on'));
    t.classList.add('on');
    filter = t.dataset.f;
    applyFilter();
  };
});

document.getElementById('rerank').onclick = async e => {
  e.target.disabled = true; e.target.textContent = '排序中…';
  try{
    const j = await postJSON('/api/rerank');
    toast(`已用新标注重排 ${j.changed} 篇，刷新中…`);
    setTimeout(()=>location.reload(), 900);
  }catch(err){
    toast('重排失败：' + err.message);
    e.target.disabled = false; e.target.textContent = '重新排序';
  }
};

document.getElementById('export').onclick = async e => {
  e.target.disabled = true;
  try{
    const j = await postJSON('/api/export');
    toast(j.count ? `已追加 ${j.count} 篇到 Paper_Reading.txt` : '没有需要追加的新论文');
  }catch(err){ toast('导出失败：' + err.message); }
  e.target.disabled = false;
};

document.addEventListener('keydown', e => {
  if(e.target.tagName === 'INPUT' || e.metaKey || e.ctrlKey || e.altKey) return;
  const v = visible(), card = v[cursor];
  const k = e.key.toLowerCase();
  if(k === 'j'){ cursor++; paintCursor(); e.preventDefault(); }
  else if(k === 'k'){ cursor--; paintCursor(); e.preventDefault(); }
  else if(!card) return;
  else if(k === 'f' || k === 'a'){ label(card, 'accept'); e.preventDefault(); }
  else if(k === 'd' || k === 'x'){ label(card, 'reject'); e.preventDefault(); }
  else if(k === 'u'){ label(card, null); e.preventDefault(); }
  else if(k === 'o'){ window.open(card.querySelector('.title a').href, '_blank'); e.preventDefault(); }
  else if(k === 'e'){ card.querySelector('.abs').classList.toggle('open'); e.preventDefault(); }
});

applyFilter();
