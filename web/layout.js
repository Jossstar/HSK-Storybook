import md5 from './vendor/md5.js'

const TABLE = 0x8000, SECTOR = 4096, FLASH = 8 * 1024 * 1024
const hex = n => '0x' + n.toString(16)
const erased = bytes => bytes.every(b => b === 255)
const round = size => Math.ceil(size / SECTOR) * SECTOR
const view = bytes => new DataView(bytes.buffer, bytes.byteOffset, bytes.length)
const overlap = (a,b) => a.at < b.at + b.size && b.at < a.at + a.size
function requireOk(ok, message) {
  if (!ok) throw new Error(message)
}

export async function inspect(loader, progress) {
  const chip = loader.chip
  requireOk(chip.CHIP_NAME === 'ESP32-C3', `Unsupported chip: ${chip.CHIP_NAME}. ESP32-C3 required.`)
  const security = loader.romSecurity ?? await loader.getSecurityInfo()
  requireOk(security?.chipId === 5 && Number.isInteger(security.flags) && security.flags >= 0 && security.flags <= 0xc0 && !(security.flags & ~0xc0) &&
    security.flashCryptCnt === 0 && !loader.secureDownloadMode, `Security check failed for secure boot, encryption or download restrictions: flags=${security?.flags}, encryption count=${security?.flashCryptCnt}`)
  requireOk(loader.IS_STUB, 'Could not load the stub. Writing disabled.')
  const size = await loader.detectFlashSize()
  requireOk(size === '8MB', `Detected ${size}. Only 8 MB flash has been tested.`)
  const major = await chip.getMajorChipVersion(loader), minor = await chip.getMinorChipVersion(loader)
  requireOk(Number.isInteger(major) && Number.isInteger(minor), 'Cannot read chip revision')
  const description = `${chip.CHIP_NAME} v${major}.${minor} · ${size} · Security flags ${hex(security.flags)} · Unencrypted`
  progress(10, description + ' · Reading bootloader and partition table…')
  async function read(at, n, onPacket) {
    const bytes = await loader.readFlash(at,n,onPacket)
    requireOk(bytes.length === n, `Incomplete read at ${hex(at)}`)
    return bytes
  }
  const prefix = await read(0,TABLE + SECTOR)
  const blank = erased(prefix)
  if (blank) {
    for (let at = prefix.length; at < FLASH; at += 0x40000) {
      progress(11 + 8 * at / FLASH, 'Checking that all flash memory is blank…')
      requireOk(erased(await read(at,Math.min(FLASH-at,0x40000))), `No partition table, but the region starting at ${hex(at)} contains data. Cannot initialize as a blank device.`)
    }
  }
  return { read, prefix, blank, description, revision: major*100 + minor }
}

export function parse(bytes) {
  const parts = [], d = view(bytes)
  for (let i=0; i<0xc00; i+=32) {
    const magic = d.getUint16(i,true)
    if (magic === 0xebeb) {
      requireOk(erased(bytes.subarray(i+2,i+16)) && erased(bytes.subarray(i+32)) &&
        md5.array(bytes.subarray(0,i)).every((v,k)=>bytes[i+16+k]===v), 'Partition table MD5 mismatch or unexpected sector data')
      requireOk(parts.some(p=>p.name==='nvs' && p.type===1 && p.sub===2 && p.size>=3*SECTOR && !p.flags), 'No usable nvs partition')
      return parts
    }
    requireOk(magic === 0x50aa, `Unknown partition table format or missing MD5 at entry ${i/32}`)
    const label = bytes.slice(i+12,i+28), end = label.indexOf(0)
    const name = new TextDecoder().decode(label.slice(0,end))
    requireOk(end>0 && label.slice(end).every(v=>!v) && /^[\x21-\x7e]+$/.test(name) && !parts.some(p=>p.name===name), `Invalid or duplicate partition name: ${name}`)
    const p = {name, type:bytes[i+2], sub:bytes[i+3], at:d.getUint32(i+4,true), size:d.getUint32(i+8,true), flags:d.getUint32(i+28,true), i}
    requireOk(p.at>=TABLE+SECTOR && p.size && p.at+p.size<=FLASH && !(p.at%(p.type===0?65536:SECTOR)) && !(p.size%SECTOR), `${name} is out of bounds, empty or misaligned`)
    const conflict = parts.find(q=>overlap(p,q))
    requireOk(!conflict, `${name} overlaps ${conflict?.name}`)
    requireOk(p.type===0 || (p.type===1 && p.sub!==0) || (p.type>=0x40 && p.type<=0xfe), `${name} has an unverified type or OTA boot mode`)
    parts.push(p)
  }
  throw new Error('Missing partition table checksum')
}

function targets(parts) {
  const apps = parts.filter(p=>p.type===0), app=apps[0], pack=parts.find(p=>p.name==='voice_pack')
  requireOk(apps.length===1 && app.name==='factory' && !app.sub && !app.flags, 'Exactly one writable factory app partition is required')
  requireOk(!pack || (pack.type===1 && pack.sub===0x41 && !pack.flags), 'Cannot overwrite voice_pack due to its type or protection flags')
  return {app,pack}
}

function adapt(table, parts, appSize, packSize) {
  const {app,pack} = targets(parts)
  if (app.size>=appSize && pack && pack.size>=packSize) return table
  requireOk(!pack || pack.at===app.at+app.size, 'Insufficient space. App and resources are not adjacent, and other partitions cannot be moved.')
  const total = app.size + (pack?.size || 0)
  requireOk(total>=appSize+packSize, `Insufficient space: app and resources need ${appSize+packSize} B, ${total} B available`)
  const out = table.slice(), d = view(out)
  const split = app.size<appSize ? appSize : total-packSize
  d.setUint32(app.i+8,split,true)
  const i = pack?.i ?? app.i+32
  const stop = (parts.length + (pack?0:1))*32
  requireOk(stop+64<=out.length, 'No room for another partition table entry')
  if (!pack) {
    out.copyWithin(i+32,i,stop)
    out.fill(0,i,i+32)
    out.set([0xaa,0x50,1,0x41],i)
    out.set(new TextEncoder().encode('voice_pack'),i+12)
  }
  d.setUint32(i+4,app.at+split,true)
  d.setUint32(i+8,total-split,true)
  out.set(md5.array(out.subarray(0,stop)),stop+16)
  return out
}

export async function imageCheck(bytes,revision,digest) {
  const d = view(bytes)
  requireOk(bytes[0]===0xe9 && bytes[1]>=1 && bytes[1]<=16 && d.getUint16(12,true)===5 && bytes[23]===1 && (bytes[3]>>4)===3, 'Unknown bootloader or incompatible image for ESP32-C3 with 8 MB flash')
  const min=d.getUint16(15,true), max=d.getUint16(17,true)
  requireOk(revision>=min && (!max || revision<=max), `Chip revision outside supported image range ${min}–${max}`)
  let pos=24, checksum=0xef
  for(let i=0;i<bytes[1];i++) {
    requireOk(pos+8<=bytes.length,'Image segment header out of bounds')
    const end=pos+8+d.getUint32(pos+4,true)
    requireOk(end<=bytes.length,'Image segment out of bounds')
    for(pos+=8;pos<end;pos++) checksum^=bytes[pos]
  }
  const n=(Math.floor(pos/16)+1)*16
  requireOk(bytes[n-1]===checksum && bytes.length===n+32 && await digest(bytes.subarray(0,n))===Array.from(bytes.slice(n),v=>v.toString(16).padStart(2,'0')).join(''), 'Image integrity check failed')
}

export async function planInstall(device, files, digest) {
  const {prefix,blank,revision,read,description} = device
  const boot=files.get(0), firmware=files.get(0x10000), resource=files.get(0x190000)
  await imageCheck(boot,revision,digest)
  await imageCheck(firmware,revision,digest)
  requireOk(boot[32]===0x50 && view(firmware).getUint32(32,true)===0xabcd5432, 'Invalid bootloader or app descriptor')
  if (!blank) {
    const existing=prefix.slice(0,boot.length)
    await imageCheck(existing,revision,digest)
    // 仅编译时间及由其产生的校验字节允许不同，启动代码与配置必须一致。
    requireOk(boot.every((v,i)=> (i>=72 && i<96) || i>=boot.length-33 || existing[i]===v), 'Bootloader code or settings differ. Cannot verify layout compatibility.')
  }
  const version=new TextDecoder().decode(boot.slice(40,72)).split('\0')[0]
  const table=blank?files.get(TABLE):prefix.slice(TABLE,TABLE+0xc00)
  const original=parse(table)
  const next=adapt(table,original,round(firmware.length),round(resource.length))
  const changed=next!==table
  if(changed && !blank) requireOk(erased(prefix.subarray(TABLE+0xc00)), 'Cannot erase the partition table sector: unexpected trailing data')
  const targetParts=parse(next)
  const {app,pack}=targets(targetParts)
  requireOk(pack && pack.size>=resource.length && app.size>=firmware.length,'Invalid generated partition plan')
  const protectedParts=original.filter(p=>p.type!==0 && p.name!=='voice_pack')
  for (const p of protectedParts) {
    const q=targetParts.find(t=>t.name===p.name)
    requireOk(q && ['at','size','type','sub','flags'].every(k=>q[k]===p[k]),`Cannot modify protected partition ${p.name}`)
  }
  const details=[description, `Bootloader ${version} · ${blank?'Initialize blank device':'Keep existing bootloader'} · Partition table ${hex(TABLE)}`, blank?'Initial layout (type/subtype start size)':'Current partitions (type/subtype start size)',
    ...original.map(p=>`${p.name} ${p.type}/${hex(p.sub)} ${hex(p.at)} ${hex(p.size)}${protectedParts.includes(p)?' protected':''}`),
    `Target: factory ${hex(app.at)} / ${hex(app.size)}, voice_pack ${hex(pack.at)} / ${hex(pack.size)}`,'Bytes to write and erase ranges (end exclusive)']
  const images=[]
  function add(name,at,data,capacity) {
    const range={at,size:round(data.length)}
    requireOk(!(at%SECTOR) && range.size<=capacity && at+range.size<=FLASH, `Erase range exceeds capacity for ${name}`)
    const conflict=[...protectedParts,...images].find(p=>overlap(p,range))
    requireOk(!conflict,`Erase range for ${name} overlaps ${conflict?.name}`)
    images.push({...range,name,address:at,data})
    details.push(`${name} ${data.length} B · ${hex(at)}–${hex(at+range.size)}`)
  }
  if(blank) add('bootloader',0,boot,TABLE)
  if(blank || changed) add('partition table',TABLE,next,SECTOR)
  if(blank || await digest(await read(app.at,firmware.length))!==await digest(firmware)) add('app firmware',app.at,firmware,app.size)
  add('learning resources',pack.at,resource,pack.size)
  return {images,details}
}
