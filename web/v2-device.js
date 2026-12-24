import {digest,usb} from './flash.js'
import {inspect,parse,imageCheck} from './layout.js'
import {S,align,part,names,plan,check,checkProfile,directory,u32} from './v2-format.js'

const TABLE=0x8000, FLASH=0x800000
const erased=n=>new Uint8Array(n).fill(255)
const hex=n=>'0x'+n.toString(16)
const same=(a,b)=>a.length===b.length && a.every((v,i)=>v===b[i])
const legacyBoot='e1a16cb21658494196d97080ecb6a0fe8b79bbd032ef2f02a7d555635fa991b6'
export function identify(table,layout) {
  const rows=parse(table), expected=layout.partitions.map(p=>[p.label,p.type,p.subtype,p.start,p.size])
  const fixed=expected.filter(([name])=>['cardid','nvs','phy_init'].includes(name))
  const contains=list=>list.every(([name,type,sub,at,size])=>rows.some(p=>!p.flags && p.name===name && p.type===type && p.sub===sub && p.at===at && p.size===size))
  if(rows.length===expected.length && contains(expected)) return 'V2'
  check(fixed.length===3 && contains(fixed.filter(([name])=>name!=='cardid')),'NVS or PHY partition mismatch. Migration is unsafe.')
  const card=part(layout,'cardid')
  if(rows.some(p=>p.name==='cardid')) {
    check(contains(fixed.filter(([name])=>name==='cardid')),'Device ID partition location, type or protection flags do not match.')
  } else {
    // 部分原厂版本把 V2 身份预留区包含在大 factory 内；迁移仍禁止写入该区。
    const conflict=rows.find(p=>p.type!==0 && p.at<card.start+card.size && p.at+p.size>card.start)
    check(!conflict,`Partition ${conflict?.name} overlaps the reserved device ID area.`)
  }
  const apps=rows.filter(p=>p.type===0)
  check(apps.length===1 && apps[0].sub===0 && apps[0].at===part(layout,'factory').start,'Only a single factory app at the standard start address is supported.')
  for(const p of rows) {
    check(!p.flags,`Partition ${p.name} has protection flags. Migration blocked.`)
    if(p.type===0 || fixed.some(([name])=>name===p.name)) continue
    check(!['study','profile','role_art','books_a','books_b'].includes(p.name),'Nonstandard study partition detected. Cannot overwrite existing study data.')
    check(p.type===1 && p.sub>=0x40 && p.sub<=0xfe,`Cannot verify that ${p.name} is a replaceable resource partition.`)
  }
  return 'compatible factory layout'
}

export async function transact(repo,mode,input,loader,approve,progress=()=>{}) {
  const {layout,load}=repo
  const {read,prefix,blank,revision}=await inspect(loader,(n)=>progress(n,'Checking device'))
  const board=blank?'blank device':identify(prefix.slice(TABLE),layout)
  if(!blank && board!=='V2' && ['profile','books','app'].includes(mode)) {
    throw Error(`The ${board} does not support direct updates because they may conflict with existing voice files. Open First-time Setup to check migration eligibility.`)
  }
  const boot=await load('firmware/bootloader.bin')
  await imageCheck(boot,revision,digest)
  check(boot[32]===0x50 && boot.length<=TABLE,'Invalid bootloader')
  if(!blank) {
    const known=await digest(prefix.slice(0,21024))===legacyBoot
    const current=prefix.slice(0,boot.length)
    if(!known) {
      await imageCheck(current,revision,digest)
      // 两个镜像都已通过完整校验。仅忽略 IDF 引导描述符的编译时间及派生的校验和、摘要。
      const stamp=new TextDecoder().decode(current.subarray(72,92))
      const sameBuild=same(current.subarray(0,72),boot.subarray(0,72)) &&
        /^[A-Z][a-z]{2} [ \d]\d \d{4} \d{2}:\d{2}:\d{2}$/.test(stamp) &&
        same(current.subarray(92,-33),boot.subarray(92,-33))
      check(same(current,boot) || sameBuild,'Unrecognized bootloader code')
    }
  }
  const initializing=mode==='init'
  if(initializing) {
    check(board!=='V2','This device is already initialized. Update the cover or study materials directly. No data was written.')
    mode='migrate'
  }
  check(mode==='migrate'?board!=='V2':mode==='restore'?!blank:board==='V2','This device layout does not support this operation. For a blank device, complete First-time Setup first.')
  const permissions={books:['books_a','books_b','role_art'],app:['factory'],profile:['profile'],migrate:['factory','books_a','books_b','role_art','profile','study','table',...(blank?['boot']:[])],restore:['restoreA','restoreB','table']}
  check(Object.hasOwn(permissions,mode),'Unknown operation')
  const card=part(layout,'cardid'),endCard=card.start+card.size
  const extra={boot:{start:0,size:TABLE},table:{start:TABLE,size:S},restoreA:{start:65536,size:card.start-65536},restoreB:{start:endCard,size:FLASH-endCard}}
  const operations=[],details=[initializing?'First-time Setup: Install the system and selected study materials.':'Confirm this operation.']
  function add(name,off,data) {
    const p=part(layout,name)??extra[name], n=align(data.length),at=p.start+off
    check(permissions[mode].includes(name) && Number.isSafeInteger(off) && off>=0 && off%S===0 && n>0 && off+n<=p.size && at+n<=FLASH && (at+n<=card.start || at>=endCard),'Blocked an out-of-bounds erase or write to '+name)
    const bytes=erased(n);bytes.set(data)
    operations.push({address:at,data:bytes})
  }
  let table
  if(mode==='restore') {
    const {data,sha256}=input
    check(data.length===FLASH && await digest(data)===sha256,'A full 8 MiB backup matching the original SHA-256 hash is required.')
    table=data.slice(TABLE,TABLE+S)
    const target=identify(table,layout)
    check(target!=='V2' && (board==='V2'||same(prefix.subarray(TABLE,TABLE+S),table)) && same(data.subarray(0,TABLE),prefix.subarray(0,TABLE)) && same(data.subarray(card.start,endCard),await read(card.start,card.size)),'The backup does not match this device or is not a legacy backup.')
    check(await approve(`Restoring the ${target} will delete V2 study records, personal settings and vocabulary books. Authorize restore?`)===true,'Restore not authorized')
    add('restoreA',0,data.slice(65536,card.start));add('restoreB',0,data.slice(endCard))
  }
  if(mode==='migrate') {
    table=await load('firmware/partition-table.bin')
    check(identify(table,layout)==='V2','Invalid target partition table')
    if(blank) add('boot',0,boot)
    else details.push('Confirm this is a compatible FoloToy AI Passport. Setup will overwrite the existing system and resources without an automatic backup. You may lose your progress. Do not unplug the device while writing.')
    for(const name of ['profile','study']) add(name,0,erased(part(layout,name).size))
  }
  if(mode==='migrate'||mode==='app') {
    const app=await load('firmware/app.bin')
    await imageCheck(app,revision,digest)
    check(u32(app,32)===0xabcd5432,'Invalid app descriptor')
    if(mode==='app') details.push(`App update only: Overwrite the factory partition (${app.length} B; ${part(layout,'factory').size-align(app.length)} B free after sector alignment). Power loss may prevent the device from starting. Your badge, study records, vocabulary books and voice files will be preserved.`)
    add('factory',0,app)
  }
  if(mode==='books'||mode==='migrate') {
    const old=[]
    if(board==='V2') for(const offset of [0,S]) {
      const d=await read(part(layout,'books_a').start+offset,S)
      try {old.push(directory(d,layout))} catch { /* 无效目录不参与代次选择 */ }
    }
    const prev=old.sort((a,b)=>b.generation-a.generation)[0]
    const p=await plan(repo,input,(prev?.generation??0)+1)
    const kept=id=>prev.role===input.role && input.ids.includes(id)
    details.push(`Books after sync (${input.role}): ${input.ids.join(', ')}; kept: ${prev?.ids.filter(kept).join(', ')||'none'}; removed: ${prev?.ids.filter(id=>!kept(id)).join(', ')||'none'}`)
    add('books_a',0,erased(2*S))
    if(!same(p.art,await read(part(layout,'role_art').start,p.art.length))) {
      add('role_art',0,erased(S));add('role_art',S,p.art.subarray(S));add('role_art',0,p.art.subarray(0,S))
    }
    for(const [i,name] of names.entries()) {
      const start=i?0:2*S, data=erased(p.used[i]-start)
      for(const b of p.blocks) if(b.part===i) data.set(b.data,b.off-start)
      if(data.length) add(name,start,data)
    }
    add('books_a',0,p.dir);add('books_a',S,p.dir)
  }
  if(mode==='profile') {
    const target=part(layout,'profile')
    check(target.start===0x210000 && target.size===0x40000,'Badge partition address or size mismatch')
    if(input!==null) checkProfile(input)
    details.push('Only the profile partition will be erased and rewritten. Study data (WEAK, KNOWN and saved position), vocabulary books, voice files and the gallery will be preserved.')
    details.push(input===null?'Permanently delete your custom cover and restore the default page.':`Replace your custom cover (${align(input.length)} B). The previous image cannot be recovered. If interrupted, write the cover again.`)
    add('profile',0,erased(target.size))
    if(input!==null) {add('profile',S,input.slice(S));add('profile',0,input.slice(0,S))}
  }
  if(table) add('table',0,table)
  if(await approve(details.join('\n'))!==true) return false
  const start=20
  const total=operations.reduce((sum,image)=>sum+image.data.length,0)
  let done=0
  for(const image of operations) {
    const size=image.data.length, hash=await digest(image.data)
    const report=(fraction,label)=>progress(start+(96-start)*(done+size*fraction)/total,label)
    report(0,'Writing data')
    await loader.writeFlash({fileArray:[image],eraseAll:false,compress:true,flashMode:'keep',flashSize:'keep',flashFreq:'keep',
      reportProgress:(_,sent,n)=>report(0.5*Math.min(1,sent/n),'Writing data')})
    report(0.5,'Verifying written data')
    const bytes=await read(image.address,size,(_,received)=>report(0.5+0.5*received/size,'Verifying written data'))
    check(await digest(bytes)===hash,`Readback failed at ${hex(image.address)}. Update stopped. Sync again or restore a backup.`)
    report(1,'Verifying written data');done+=size
  }
  return true
}

async function resetToApp(transport) {
  // 当前网页串口库的 hard_reset 只释放 RTS，需先触发复位并退出下载模式。
  await transport.setDTR(false)
  await transport.setRTS(true)
  await new Promise(resolve=>setTimeout(resolve,100))
  await transport.setRTS(false)
}

export async function finishUpdate(transport) {
  transport.flushInput()
  await resetToApp(transport)
  const decoder=new TextDecoder()
  const until=performance.now()+6000
  while(performance.now()<until) {
    if(/HSK\d+ loaded\. Free=/.test(decoder.decode(transport.peek()))) return true
    await new Promise(resolve=>setTimeout(resolve,40))
  }
  return false
}

export async function syncDevice(repo,mode,input,progress=()=>{}) {
  check(navigator.serial,'Use Chrome or Edge on a desktop computer.')
  const matches=p=>Object.keys(usb).every(k=>p.getInfo()[k]===usb[k])
  const ports=(await navigator.serial.getPorts()).filter(matches)
  let port
  try {
    port=ports.length===1?ports[0]:await navigator.serial.requestPort({filters:[usb]})
  } catch(e) {
    if(e.name==='NotFoundError') return false
    throw e
  }
  check(matches(port),'USB device mismatch')
  progress(3,'Connecting to device')
  const {ESPLoader,Transport}=await import('./vendor/esptool.js')
  class Loader extends ESPLoader {
    async runStub(){this.romSecurity=await this.getSecurityInfo();return super.runStub()}
  }
  const transport=new Transport(port),loader=new Loader({transport,baudrate:460800,terminal:{clean(){},write(){},writeLine(){}}})
  try {
    await loader.main()
    const daily=mode==='books' || (mode==='profile' && input!==null)
    const ok=await transact(repo,mode,input,loader,msg=>daily || confirm(msg),progress)
    if(!ok) {await resetToApp(transport);return false}
    progress(98,'Verification passed. Starting device…')
    try {
      const confirmed=await finishUpdate(transport)
      progress(100,confirmed?'Update complete. Device started.':'Write verified. Startup not confirmed. Check the device screen.')
    } catch(e) {
      progress(100,`Write verified. Communication lost during startup: ${e.message}`)
    }
    return true
  } finally {await transport.disconnect().catch(()=>{})}
}
