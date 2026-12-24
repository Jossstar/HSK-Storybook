import { crc32, digest, request, resource } from './flash.js'

export const S = 4096, COMMIT = 0xc0dec0de
export const align = n => Math.ceil(n / S) * S
export const view = d => new DataView(d.buffer, d.byteOffset, d.length)
const decoder = new TextDecoder('utf-8', {fatal:true})
const encoder = new TextEncoder()
const u16 = (d,i) => view(d).getUint16(i,true)
export const u32 = (d,i) => view(d).getUint32(i,true)
const put16 = (d,i,n) => view(d).setUint16(i,n,true)
export const put = (d,i,n) => view(d).setUint32(i,n,true)
export function check(ok,msg) { if (!ok) throw Error(msg) }
const validId = id => Number.isInteger(id) && id>0 && id<=65535
const validRole = id => typeof id==='string' && /^[a-zA-Z0-9_-]{1,16}$/.test(id)
const unique = (items,key) => items.length && new Set(items.map(x=>x[key])).size===items.length
export const part = (layout,name) => layout.partitions.find(p=>p.label===name)
export const names = ['books_a','books_b']

export function validateIndex(index,files) {
  check(index.format==='hsk-v2-index' && index.version===2 && unique(index.books,'id') && unique(index.roles,'id') && unique(index.firmware,'name'),'Invalid index format or duplicate ID')
  function verify(f,path) {
    const row = files.get(path)
    check(row && f.path===path && f.sha256===row.sha256 && f.size===row.size,'Missing or mismatched resource: '+path)
  }
  for(const b of index.books) check(validId(b.id) && [1,2].includes(b.level) && Number.isInteger(b.count) && b.count>=1 && b.count<=60 && typeof b.title==='string' && b.title.trim(),'Invalid book index')
  for(const r of index.roles) {
    check(validRole(r.id) && typeof r.name==='string' && r.name.trim() && unique(r.books,'book'),'Invalid character or duplicate book')
    check(r.avatar===`roles/${r.id}/avatar.png` && files.has(r.avatar),'Missing or mismatched character avatar')
    verify(r.gallery,`roles/${r.id}/gallery.bin`)
    for(const b of r.books) {
      const book=index.books.find(x=>x.id===b.book)
      check(book && book.count+1===b.cards && typeof b.audio==='boolean','Invalid book reference or sentence count')
      verify(b,`roles/${r.id}/books/${b.book}.book`)
    }
  }
  for(const f of index.firmware) {
    check(['bootloader','partition-table','app'].includes(f.name),'Unknown firmware')
    verify(f,`firmware/${f.name}.bin`)
  }
  return index
}

export async function repository(base) {
  const manifest=await (await request(resource('manifest.json',base))).json()
  check(manifest.format==='hsk-v2-staging' && manifest.version===2 && unique(manifest.files,'path'),'Invalid manifest')
  const files=new Map(manifest.files.map(f=>[f.path,f]))
  async function load(path) {
    const f=files.get(path)
    check(f && Number.isInteger(f.size) && f.size>0 && f.size<=8388608 && /^[a-f0-9]{64}$/.test(f.sha256),`Missing or invalid published file: ${path}`)
    const data=new Uint8Array(await (await request(resource(path,base))).arrayBuffer())
    check(data.length===f.size && await digest(data)===f.sha256,`SHA-256 check failed: ${path}`)
    return data
  }
  const [raw,indexRaw,local]=await Promise.all([load('layout.json'),load('index.json'),request(resource('/generated/layout_v2.json',base))])
  check(await digest(raw)===await digest(await local.arrayBuffer()),'Layout does not match the locally generated layout')
  const layout=JSON.parse(decoder.decode(raw)), index=validateIndex(JSON.parse(decoder.decode(indexRaw)),files)
  check(layout.version===2 && layout.eraseBlock===S && layout.flashSize===8388608,'Unsupported layout')
  return {layout,index,load}
}

function header(d,magic,n,offset) {
  check(d.length>=n && decoder.decode(d.subarray(0,4))===magic && u16(d,4)===1,magic+' format error')
  const tmp=new Uint8Array(d.subarray(0,n))
  put(tmp,offset,0)
  check(crc32(tmp)===u32(d,offset),magic+' CRC mismatch')
}
function roleAt(d,at) {
  const role=decoder.decode(d.subarray(at,at+16)).replace(/\0+$/,'')
  check(validRole(role),'Invalid character ID')
  return role
}
export function gallery(d,role,budget) {
  header(d,'RGA2',60,32)
  const n=u16(d,6), start=u32(d,24), size=u32(d,28)
  check(roleAt(d,40)===role && !u32(d,56) && u32(d,36)===COMMIT && n>=1 && n<=4096 && u32(d,12)===S && u32(d,16)===24*n && start%S===0 && start>=S+24*n && align(start+size)===d.length && crc32(d.subarray(S,S+24*n))===u32(d,20),'Corrupt gallery directory or wrong character')
  const ids=new Set(), spans=[], images=[]
  let pixels=0
  for(let i=S;i<S+24*n;i+=24) {
    const id=u16(d,i), w=u16(d,i+2), h=u16(d,i+4), fmt=u16(d,i+6), off=u32(d,i+8), len=u32(d,i+12)
    check(!ids.has(id) && id!==65535 && ((w===56 && h===32)||(w===192 && h===112)) && fmt<=1 && off%2===0 && len===w*h*2+fmt*Math.ceil(w*h/8) && !u32(d,i+20) && off+len<=size && crc32(d.subarray(start+off,start+off+len))===u32(d,i+16),'Image out of bounds or CRC mismatch')
    images.push({id,w,h,data:d.subarray(start+off,start+off+w*h*2)})
    ids.add(id); spans.push([off,off+len]); pixels+=w*h*2
  }
  spans.sort((a,b)=>a[0]-b[0])
  check(spans.every(([a],i)=>!i || a>=spans[i-1][1]) && pixels<=budget.role_art_static && d.length<=budget.role_art_total && d.length-pixels<=budget.role_art_dynamic,'Images overlap or gallery exceeds size limit')
  return {ids,generation:u32(d,8),pixels,images}
}
export function bookData(d,book,file,ids) {
  header(d,'BKP2',32,28)
  const n=u16(d,10), end=32+n*32, textEnd=end+u32(d,20)
  check(validId(book.id) && book.id===u16(d,6) && file.book===book.id && d[8]===book.level && [1,2].includes(d[8]) && d[9]===Number(file.audio) && n===book.count+1 && n===file.cards && n>=2 && n<=61 && u16(d,12)===32 && !u16(d,14) && u32(d,16)===file.contentVersion && file.textBytes===textEnd-end && file.audioBytes===d.length-textEnd && textEnd<=d.length,'Invalid book reference, count or length')
  const text=d.subarray(end,textEnd), table=new Uint8Array(d.subarray(0,end))
  check(crc32(text)===u32(d,24),'Text CRC mismatch')
  table.set(encoder.encode('BKC2')); table[9]=0; table.fill(0,16,32)
  const blocks=[{kind:'table',data:table},{kind:'text',data:text}]
  let t=0,a=0
  for(let i=0;i<n;i++) {
    const p=32+i*32, flags=u16(d,p+2), len=u16(d,p+8), img=u16(d,p+10), audio=u32(d,p+20)
    check(u16(d,p)===i && flags===((i?0:4)|(img===65535?0:2)|(audio?1:0)) && u32(d,p+12)===255,'Invalid card index')
    check(img===65535 || ids.has(img),'Missing image: '+img)
    const segment=text.subarray(t,t+len)
    check(len && u32(d,p+4)===t && segment.length===len && crc32(segment)===u32(d,p+28) && segment.at(-1)===0 && decoder.decode(segment).split('\0').length===6,'Invalid card text')
    t+=len
    check(u32(d,p+16)===(audio?a:0),'Invalid audio offset')
    const blob=d.subarray(textEnd+a,textEnd+a+audio)
    check(blob.length===audio && crc32(blob)===u32(d,p+24),'Audio out of bounds or CRC mismatch')
    if(audio) blocks.push({kind:'audio',data:blob,record:p})
    a+=audio
  }
  check(t===text.length && a===d.length-textEnd && !!a===file.audio,'Invalid audio flag or unexpected trailing data')
  return {blocks,book,file}
}

// 已校验的 BKP2 包中，第 0 张是角色介绍，例句从第 1 张开始。
export function previewCard(data,index) {
  const count=u16(data,10)
  check(Number.isInteger(index) && index>0 && index<count,'Example sentence number out of range')
  const row=32+index*32, start=32+count*32+u32(data,row+4)
  const [chinese,english,,pinyin]=decoder.decode(data.subarray(start,start+u16(data,row+8))).split('\0')
  return {chinese,english,pinyin,image:u16(data,row+10)}
}

export function select(index,role,ids) {
  check(validRole(role) && ids.length>=1 && ids.length<=4 && ids.every(validId) && new Set(ids).size===ids.length,'Choose 1–4 distinct, valid books')
  const r=index.roles.find(x=>x.id===role)
  check(r,'Character not found')
  return ids.map(id=>{
    const f=r.books.find(x=>x.book===id)
    check(f?.path===`roles/${role}/books/${id}.book`,'Mixed characters or missing resources')
    return f
  })
}
export function recommend(role) {
  const ids=role.books.map(b=>b.book).sort((a,b)=>a-b)
  const start=ids.findIndex((id,i)=>[1,2,3].every(k=>ids[i+k]===id+k))
  return ids.slice(Math.max(start,0),Math.max(start,0)+4)
}
export function capacity(n,b) {
  return n<=b.install_hard_cap && b.books_total-n>=b.install_reserve_min
}
export function place(books,layout) {
  const limits=names.map(name=>part(layout,name).size), used=[2*S,0], blocks=[]
  let closed=false
  const fits=(p,n)=>used[p]+n<=limits[p] && (p===0 || !closed)
  for(const book of books) {
    const total=book.blocks.reduce((n,b)=>n+align(b.data.length),0)
    const whole=fits(1,total)?1:fits(0,total)?0:null
    for(const block of book.blocks) {
      const n=align(block.data.length)
      if(whole===null && !fits(1,n)) closed=true
      const p=whole??(closed?0:1)
      check(n>0 && fits(p,n),`Not enough space in a single A/B partition. Try removing book ${book.book.id}.`)
      Object.assign(block,{part:p,off:used[p]}); used[p]+=n; blocks.push(block)
    }
  }
  const fragment=closed?limits[1]-used[1]:0,total=used[0]+used[1]+fragment
  check(capacity(total,layout.budgets),`${total} B exceeds the storage limit or uses reserved space. Try removing book ${books.at(-1).book.id}.`)
  return {blocks,used,fragment,total,limits}
}
export async function prepare(repo,role,ids) {
  const files=select(repo.index,role,ids), r=repo.index.roles.find(x=>x.id===role)
  const [art,...packages]=await Promise.all([r.gallery,...files].map(f=>repo.load(f.path)))
  return {role,ids:[...ids],art,packages}
}
export async function plan(repo,input,generation=1) {
  const {index,layout}=repo,{role,ids,art,packages}=input
  const files=select(index,role,ids), g=index.roles.find(x=>x.id===role).gallery
  check(packages.length===files.length && generation>=1 && generation<=0xffffffff,'Invalid generation or file count')
  await Promise.all([g,...files].map(async(f,i)=>{
    const data=i?packages[i-1]:art
    check(data.length===f.size && await digest(data)===f.sha256,'Resource SHA-256 mismatch')
  }))
  const ga=gallery(art,role,layout.budgets)
  check(ga.ids.size===g.images && ga.pixels===g.staticBytes,'Gallery does not match the manifest')
  for(let i=0;i<ga.ids.size;i++) check(!u16(art,S+i*24+6),'This device only supports opaque RGB565 images')
  const books=files.map((f,i)=>bookData(packages[i],index.books.find(b=>b.id===f.book),f,ga.ids))
  const bill=place(books,layout), dir=new Uint8Array(S).fill(255), end=48+48*books.length
  dir.fill(0,0,end); dir.set(encoder.encode('HSD2')); put16(dir,4,1); put16(dir,6,books.length)
  put(dir,8,generation); put(dir,12,ga.generation); put(dir,20,COMMIT); dir.set(encoder.encode(role),24); put(dir,40,bill.total)
  books.forEach(({blocks:[table,text,...audio],book,file},i)=>{
    for(const b of audio) { table.data[b.record+12]=b.part; put(table.data,b.record+16,b.off) }
    put(table.data,16,crc32(table.data))
    const p=48+48*i
    put16(dir,p,book.id); dir[p+2]=book.level; dir[p+3]=table.part; put16(dir,p+4,file.cards); put16(dir,p+6,Number(file.audio))
    ;[table.off,table.data.length,crc32(table.data),file.contentVersion,text.part,text.off,text.data.length,crc32(text.data)].forEach((v,j)=>put(dir,p+8+4*j,v))
  })
  put(dir,16,crc32(dir.subarray(0,end)))
  return {...bill,dir,download:files.reduce((n,f)=>n+f.size,g.size),art}
}
export function directory(d,layout) {
  const n=u16(d,6), end=48+48*n
  check(n>=1 && n<=4 && d.length===S && u32(d,8)>0 && u32(d,20)===COMMIT && !u32(d,44) && d.subarray(end).every(v=>v===255) && capacity(u32(d,40),layout.budgets),'Invalid directory')
  header(d,'HSD2',end,16)
  const ids=[],spans=[]
  for(let i=48;i<end;i+=48) {
    const id=u16(d,i),cards=u16(d,i+4)
    check(id && !ids.includes(id) && [1,2].includes(d[i+2]) && cards>=2 && cards<=61 && u16(d,i+6)<=1 && u32(d,i+12)===32+cards*32 && !u32(d,i+40) && !u32(d,i+44),'Invalid directory entry')
    ids.push(id)
    for(const [p,off,len] of [[d[i+3],u32(d,i+8),u32(d,i+12)],[u32(d,i+24),u32(d,i+28),u32(d,i+32)]]) {
      check(p<=1 && !(off%S) && (p || off>=2*S) && len && off+len<=part(layout,names[p]).size && !spans.some(([q,a,b])=>q===p && a<off+len && off<b),'Directory entries overlap or are out of bounds')
      spans.push([p,off,off+len])
    }
  }
  return {ids,role:roleAt(d,24),generation:u32(d,8)}
}
const baseEnd=S+153600, motionStart=align(baseEnd), profileLimit=240*1024
function slotBytes({x,y,w,h},count,previous) {
  check([x,y,w,h,count].every(Number.isInteger) && w>0 && h>0 && x>=0 && x+w<=240 && (x+w<=52 || x>=188) && y>=70 && y+h<=220 && count>=2 && count<=4,'Animation slot outside the safe area or invalid frame count')
  check(previous.every(r=>x+w<=r.x || r.x+r.w<=x || y+h<=r.y || r.y+r.h<=y),'Animation slots overlap')
  return Math.ceil(w*h/2)*count
}
function motionSize(slots,fps) {
  check(slots.length>=1 && slots.length<=8 && Number.isInteger(fps) && fps>=3 && fps<=5,'Invalid animation slot count or frame rate')
  return slots.reduce((n,r,i)=>n+slotBytes(r,r.frames.length,slots.slice(0,i)),64+16*slots.length)
}
export function profile(image,show,animation=null) {
  check(image.length===153600,'Invalid cover size')
  const size=animation?motionSize(animation.slots,animation.fps):0
  const total=size?align(motionStart+size):baseEnd
  check(total<=profileLimit,'Badge exceeds the 240 KiB limit (16 KiB reserved)')
  const d=new Uint8Array(total).fill(255)
  d.fill(0,0,28); d.set(encoder.encode('PRF2')); put16(d,4,1); put16(d,6,Number(show)); put(d,8,image.length); put(d,12,crc32(image)); put(d,20,COMMIT); put(d,16,crc32(d.subarray(0,28))); d.set(image,S)
  if(animation) {
    const {palette,slots,fps}=animation, a=d.subarray(motionStart,motionStart+size)
    check(palette instanceof Uint16Array && palette.length===16 && palette[0]===0,'Invalid animation palette')
    a.fill(0); a.set(encoder.encode('ANM2')); put16(a,4,2); a[6]=slots.length; a[7]=fps
    put(a,8,size); put(a,16,u32(d,12)); palette.forEach((c,i)=>put16(a,32+2*i,c))
    let off=64+16*slots.length
    slots.forEach(({x,y,w,h,frames},i)=>{
      const t=64+16*i
      ;[x,y,w,h].forEach((v,j)=>put16(a,t+2*j,v))
      a[t+8]=frames.length; put(a,t+12,off)
      for(const frame of frames) {
        check(frame instanceof Uint8Array && frame.length===w*h && frame.every(v=>v<16),'Invalid indexed animation frame')
        for(let j=0;j<frame.length;j+=2) a[off++]=(frame[j]<<4)|(frame[j+1]??0)
      }
    })
    put(a,12,crc32(a))
  }
  return d
}
export function checkProfile(d) {
  header(d,'PRF2',28,16)
  check(d.length>=baseEnd && d.length<=profileLimit && u16(d,6)<=1 && u32(d,8)===153600 && u32(d,12)===crc32(d.subarray(S,baseEnd)) && u32(d,20)===COMMIT && !u32(d,24),'Corrupt cover image')
  if(d.length===baseEnd) return
  const a=d.subarray(motionStart)
  check(a.length>=80 && d.length%S===0 && decoder.decode(a.subarray(0,4))==='ANM2' && u16(a,4)===2 && a[6]>=1 && a[6]<=8 && a[7]>=3 && a[7]<=5,'Invalid animation header')
  const size=u32(a,8), tableEnd=64+16*a[6]
  check(size>=tableEnd && align(size)===a.length && u32(a,16)===u32(d,12) && a.subarray(20,34).every(v=>!v),'Invalid animation length or mismatched base image')
  const copy=new Uint8Array(a.subarray(0,size)); put(copy,12,0)
  check(crc32(copy)===u32(a,12),'Animation CRC32 mismatch')
  const slots=[]
  let off=tableEnd
  for(let t=64;t<tableEnd;t+=16) {
    const r={x:u16(a,t),y:u16(a,t+2),w:u16(a,t+4),h:u16(a,t+6)}
    check(u32(a,t+12)===off && !a[t+9] && !u16(a,t+10),'Invalid animation offset')
    off+=slotBytes(r,a[t+8],slots); slots.push(r)
  }
  check(off===size,'Animation data out of bounds')
}
