import {gallery,repository,prepare,plan,recommend,previewCard} from './v2-format.js'
import {editor} from './v2-cover.js'
import {syncDevice} from './v2-device.js'

const $=id=>document.getElementById(id), all=selector=>document.querySelectorAll(selector)
const base=new URL('/v2/',location.href), serial=!!navigator.serial
const bookLabel=b=>`${b.id} · ${b.id===1?'HSK 1 · Classic Storybook':b.title}`
const kib=n=>`${(n/1024).toLocaleString('en-US',{maximumFractionDigits:2})} KiB`
let repo,role,ids=[],revision=0,ready=null,busy=false,coverReady=false
$('serial').textContent=serial?'Allow access on first connection. Keep the device plugged in during updates.':'Preview only. Use Chrome or Edge on a computer to connect.'
for(const tab of all('[data-panel]')) tab.onclick=()=>{
  if(!busy) $('transfer').hidden=true
  for(const panel of all('.panel')) panel.hidden=panel.id!==tab.dataset.panel
  for(const other of all('[data-panel]')) other.setAttribute('aria-pressed',other===tab)
}
function enable() {
  for(const button of all('[data-mode]')) {
    const {mode}=button.dataset
    button.disabled=busy || !serial || !repo || (['books','init'].includes(mode) && !ready) || (button.id==='writeCover' && !coverReady)
  }
}
const cover=editor(ok=>{coverReady=ok;enable()})
function button(parent,title,detail,click) {
  const el=document.createElement('button'), small=document.createElement('small')
  small.textContent=detail;el.append(title,small);el.onclick=click;$(parent).append(el)
  return el
}
function drawArt(canvas,{w,h,data}) {
  canvas.width=w;canvas.height=h
  const ctx=canvas.getContext('2d'),img=ctx.createImageData(w,h)
  for(let i=0;i<w*h;i++) {
    const p=data[2*i]|data[2*i+1]<<8
    img.data.set([(p>>11)*255/31,((p>>5)&63)*255/63,(p&31)*255/31,255],4*i)
  }
  ctx.putImageData(img,0,0)
}
function preview(input,preferred) {
  const book=$('previewBook'), sentence=$('sentence')
  const images=gallery(input.art,input.role,repo.layout.budgets).images
  const books=input.ids.map(id=>repo.index.books.find(b=>b.id===id))
  book.replaceChildren(...books.map(b=>new Option(bookLabel(b),b.id)))
  book.value=input.ids.includes(preferred)?preferred:input.ids[0]
  sentence.oninput=()=>{
    const card=previewCard(input.packages[book.selectedIndex],+sentence.value)
    const image=images.find(item=>item.id===card.image)
    $('lessonArt').hidden=!image
    if(image) drawArt($('lessonArt'),image)
    $('lessonChinese').textContent=card.chinese
    $('lessonPinyin').textContent=card.pinyin
    $('lessonEnglish').textContent=card.english
    $('sentenceNumber').value=`Sentence ${sentence.value} of ${sentence.max}`
  }
  book.onchange=()=>{
    sentence.max=books[book.selectedIndex].count
    sentence.value=1;sentence.oninput()
  }
  book.onchange();$('lesson').hidden=false
}
async function update(preferred) {
  $('lesson').hidden=true
  const token=++revision, selected=[...ids], full=ids.length===4
  ready=null; enable()
  $('limit').textContent=full?'You’ve selected 4 books. Deselect one to add another.':'Select up to 4 books in reading order. Unavailable books are grayed out.'
  for(const el of $('roles').children) el.setAttribute('aria-pressed',el.dataset.role===role.id)
  for(const el of $('books').children) {
    const id=Number(el.dataset.book), file=role.books.find(b=>b.book===id), order=ids.indexOf(id)
    el.disabled=!file || (full && order===-1)
    el.setAttribute('aria-pressed',order!==-1)
    el.querySelector('small').textContent=(order===-1?'':`#${order+1} · `)+`${el.dataset.count} sentences · ${file?(file.audio?'Audio':'No audio'):'Unavailable'}`
  }
  const count=ids.reduce((n,id)=>n+repo.index.books.find(b=>b.id===id).count,0)
  $('title').textContent=`${role.name} · ${ids.length} / 4 books · ${count} sentences`
  $('meta').textContent=ids.map(id=>`Book ${id}`).join(' → ')
  $('budget').value=0;$('bill').textContent='';$('warning').textContent=ids.length?'Checking files and storage space…':'Select at least one book.'
  $('setupSelection').textContent=ids.length?'':'Select at least one book under “Sync learning materials”.'
  if(!ids.length) return
  try {
    const input=await prepare(repo,role.id,selected)
    if(token!==revision) return
    const bill=await plan(repo,input)
    if(token!==revision) return
    const b=repo.layout.budgets
    $('budget').max=b.install_hard_cap;$('budget').value=bill.total
    $('bill').textContent=[`Download including artwork: ${kib(bill.download)}`,
      ...bill.used.map((n,i)=>`Book storage ${i?'B':'A'}: ${kib(n)} / ${kib(bill.limits[i])}`),
      `Total book storage: ${kib(bill.total)} / ${kib(b.books_total)}`,`Includes both indexes and padding. Unused gaps: ${kib(bill.fragment)}`,
      `Available: ${kib(b.install_hard_cap-bill.total)} · Reserved: ${kib(b.install_reserve_min)}`,
      `Artwork: ${kib(input.art.length)} / ${kib(b.role_art_total)}`,`Separate storage: cover ${kib(b.profile_total)} · progress ${kib(b.study_total)}`].join('\n')
    $('warning').textContent=role.books.some(f=>ids.includes(f.book) && !f.audio)?'Some books include only text and illustrations, without audio.':''
    preview(input,preferred)
    ready=input;enable()
  } catch(e) {
    if(token!==revision) return
    $('setupSelection').textContent=$('warning').textContent=e.message
  }
}
async function switchRole(r) {
  role=r; ids=recommend(role);update()
  $('poses').replaceChildren();$('artTitle').textContent='Checking artwork…'
  try {
    const art=await repo.load(r.gallery.path)
    if(role!==r) return
    const {images}=gallery(art,r.id,repo.layout.budgets)
    const names='Portrait Reading Talking Drinking Eating Resting Greeting Thinking Happy Traveling'.split(' ')
    $('artTitle').textContent=`${r.name} · ${images.length} illustrations · Click to enlarge`
    for(const {id,w,h,data} of images) {
      const label=(w===192 && names[id-1]) || `Illustration ${id}`
      const canvas=document.createElement('canvas'),btn=document.createElement('button')
      drawArt(canvas,{w,h,data});btn.append(canvas,label);$('poses').append(btn)
      btn.onclick=()=>{
        $('caption').textContent=`${r.name} · ${label} · ${w} × ${h}`
        $('large').width=w;$('large').height=h;$('large').getContext('2d').drawImage(canvas,0,0)
        $('zoom').showModal()
      }
    }
  } catch(e) {if(role===r) $('artTitle').textContent=e.message}
}
async function start() {
  repo=await repository(base)
  for(const r of repo.index.roles) {
    const name=document.createElement('span')
    name.lang='zh-Hans';name.translate=false;name.textContent=r.name
    const el=button('roles',name,`${r.books.filter(b=>b.audio).length} books with audio`,()=>{if(role!==r) switchRole(r)})
    el.dataset.role=r.id
    if(r.avatar===`roles/${r.id}/avatar.png`) {
      const img=new Image();img.alt='';el.prepend(img)
      repo.load(r.avatar).then(bytes=>{
        img.src=URL.createObjectURL(new Blob([bytes],{type:'image/png'}))
        img.onload=()=>URL.revokeObjectURL(img.src)
      }).catch(()=>{img.alt='Avatar unavailable'})
    }
  }
  for(const b of repo.index.books) {
    const el=button('books',bookLabel(b),'',()=>{
      if(ids.includes(b.id)) ids=ids.filter(id=>id!==b.id)
      else if(ids.length<4) ids.push(b.id)
      update(ids.includes(b.id)?b.id:+$('previewBook').value)
    })
    el.dataset.book=b.id;el.dataset.count=b.count
  }
  $('recommend').disabled=false;$('recommend').onclick=()=>switchRole(role)
  $('notice').textContent='';switchRole(repo.index.roles[0])
}
start().catch(e=>{
  $('setupSelection').textContent='Setup requires the learning materials.'
  $('notice').textContent=`Could not load the library: ${e.message} You can still preview your cover.`
})

for(const button of all('[data-mode]')) button.onclick=async()=>{
  if(busy || button.disabled) return
  const mode=button.dataset.mode
  busy=true;enable()
  for(const el of all('.panel,#modes')) el.inert=true
  const progress=(percent,stage)=>{
    const n=Math.floor(percent)
    $('transferBar').value=n
    $('transferLabel').textContent=`${stage} · ${n}%${n<100?' · Keep the device connected':''}`
  }
  $('notice').textContent=''
  $('transfer').hidden=false
  progress(0,'Preparing to connect')
  $('transfer').scrollIntoView({block:'nearest'})
  try {
    const input=mode==='profile'?cover():ready
    const ok=await syncDevice(repo,mode,input,progress)
    $('transfer').hidden=!ok
  } catch(e) {
    $('transfer').hidden=true
    $('notice').textContent=`Update incomplete: ${e.message}`
  }
  finally {
    for(const el of all('.panel,#modes')) el.inert=false
    busy=false;enable()
  }
}
