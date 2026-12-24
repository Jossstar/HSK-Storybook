import { planInstall, inspect } from './layout.js'
// 发布索引中的段标识，不作为设备写入地址。
const TABLE = 0x8000, APP = 0x10000, PACK = 0x190000
const limits = new Map([[0, TABLE], [TABLE, 0xc00], [APP, 8388608], [PACK, 8388608]])
const names = new Map([[0, 'bootloader'], [TABLE, 'partition table'], [APP, 'app firmware'], [PACK, 'learning resources']])
export const usb = { usbVendorId: 0x303a, usbProductId: 0x1001 }

function check(ok, message) {
  if (!ok) throw new Error(message)
}

export function resource(path, base) {
  check(typeof path === 'string' && path.trim(), 'Missing resource URL')
  const url = new URL(path, base)
  check(url.origin === new URL(base).origin && ['http:', 'https:'].includes(url.protocol) &&
    !url.username && !url.password, 'Resources must share the index origin')
  return url.href
}

export async function request(url) {
  const response = await fetch(url, { cache: 'no-store', credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(90000) })
  check(response.ok, `Request failed (HTTP ${response.status})`)
  return response
}

export function validateIndex(index, base) {
  const { books, roles, packs, firmware } = index
  check([books, roles, packs, firmware].every(Array.isArray), 'Invalid index format')
  check(books.length && roles.length, 'No books or characters available')
  const text = s => typeof s === 'string' && s.trim().length
  const positive = n => Number.isSafeInteger(n) && n > 0
  check(books.every(b => positive(b.id) && b.id <= 65535 && text(b.title) && [1, 2].includes(b.level) && positive(b.count) && b.count <= 60) &&
    roles.every(r => text(r.id) && text(r.name)), 'Incomplete book or character details')
  for (const items of [books, roles]) check(new Set(items.map(x => x.id)).size === items.length, 'Duplicate index ID')
  roles.forEach(r => resource(r.avatar, base))
  const bookIds = new Set(books.map(b => b.id)), roleIds = new Set(roles.map(r => r.id))
  check(packs.every(p => bookIds.has(p.book) && roleIds.has(p.role)), 'Resource references an unknown book or character')
  check(new Set(packs.map(p => `${p.book}:${p.role}`)).size === packs.length &&
    packs.every(p => typeof p.audio === 'boolean'), 'Duplicate resource pack or missing audio flag')
  return index
}

export function checkFile(file, address, base) {
  check(file && Number.isSafeInteger(file.size) && file.size > 0 && file.size <= limits.get(address), 'Invalid file size or file too large for partition')
  check(/^[a-f0-9]{64}$/.test(file.sha256), 'Missing or invalid SHA-256 hash')
  resource(file.url, base)
}

export function checkFirmware(files, base) {
  check(files.length === 3 && [0, TABLE, APP].every(a => files.some(f => f.address === a)), 'Firmware incomplete. Only resource pack downloads are available.')
  for (const f of files) checkFile(f, f.address, base)
  check(files.find(f => f.address === TABLE).size === 3072, 'Invalid published partition table length')
}

export async function digest(data) {
  const bytes = new Uint8Array(await crypto.subtle.digest('SHA-256', data))
  return Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('')
}

export function crc32(...chunks) {
  let crc = -1
  for (const bytes of chunks) for (const byte of bytes) {
    crc ^= byte
    for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0)
  }
  return ~crc >>> 0
}

export async function download(file, base, address = PACK, selection) {
  checkFile(file, address, base)
  const response = await request(resource(file.url, base))
  const data = new Uint8Array(await response.arrayBuffer())
  check(data.length === file.size && await digest(data) === file.sha256, `Size or SHA-256 check failed for ${names.get(address)}`)
  if (address === PACK) {
    const view = new DataView(data.buffer)
    const text = new TextDecoder()
    check(data.length >= 32 && text.decode(data.slice(0, 4)) === 'VPK1' && view.getUint16(4, true) === 1 &&
      view.getUint32(8, true) === data.length, 'Invalid resource pack header')
    const n = view.getUint16(6, true), meta = 32 + 28 * n
    check(n === selection.book.count + 1 && meta + 8 <= data.length &&
      text.decode(data.slice(meta, meta + 4)) === 'HSK2' && view.getUint16(meta + 4, true) === selection.book.id &&
      data[meta + 6] === selection.book.level && data[meta + 7] === n - 1 &&
      text.decode(data.slice(meta + 8, data.indexOf(0, meta + 8))) === selection.role.name, 'Resource pack does not match the selected book or character')
    const u32 = at => view.getUint32(at, true)
    let cursor = meta + u32(12)
    check(u32(16) === 8000 && u32(20) === 2 && cursor <= data.length && u32(12) >= 9 && u32(12) <= 65536 &&
      crc32(data.subarray(0,24),data.subarray(32,meta)) === u32(24) && crc32(data.subarray(meta,cursor)) === u32(28), 'Resource directory or metadata check failed')
    for (let i = 0; i < n; i++) {
      const entry = 36 + i * 28
      check(Boolean(u32(entry + 4)) === selection.audio, 'Audio does not match the selection')
      for (const field of [entry, entry + 12]) {
        const offset = u32(field), size = u32(field + 4)
        check(offset === (size ? cursor : 0) && cursor + size <= data.length &&
          crc32(data.subarray(cursor,cursor + size)) === u32(field + 8), `Resource ${i + 1} is out of bounds or failed the CRC check`)
        cursor += size
      }
    }
    check(cursor === data.length, 'Unexpected data at the end of the resource pack')
  }
  if (address === 0 || address === APP) {
    check(data.length >= 24 && data[0] === 0xe9 && data[12] === 5 && data[13] === 0, 'Firmware is not an ESP32-C3 image')
  }
  return data
}


export async function install({ loader, port, firmware, pack, base, selection, confirmPlan, progress }) {
  checkFirmware(firmware, base)
  checkFile(pack, PACK, base)
  const info = port.getInfo()
  check(Object.keys(usb).every(k => info[k] === usb[k]), 'Select the built-in USB serial port on your device')
  progress(4, 'Detecting chip and flash memory…')
  await loader.main()
  try {
    const device = await inspect(loader, progress)
    const files = new Map(firmware.map(f => [f.address, f]))
    files.set(PACK, pack)
    const dataById = new Map()
    for (const [id, file] of files) {
      progress(20 + 3 * dataById.size, `Downloading and verifying ${names.get(id)}…`)
      dataById.set(id, await download(file, base, id, selection))
    }
    const { images, details } = await planInstall(device, dataById, digest)
    for (const image of images) image.sha256 = await digest(image.data)
    if (await confirmPlan(details) !== true) return false
    for (const [i, image] of images.entries()) {
      const { address, data } = image
      const update = (fraction, action) => progress(35 + 63 * (i + fraction) / images.length,
        `${action} ${image.name} (${i + 1}/${images.length}). Do not unplug the device.`)
      update(0, 'Writing')
      await loader.writeFlash({ fileArray: [image], eraseAll: false, compress: true,
        flashMode: 'keep', flashSize: 'keep', flashFreq: 'keep',
        reportProgress: (_, sent, total) => update(0.8 * sent / total, 'Writing') })
      update(0.8, 'Reading back')
      const readback = await loader.readFlash(address, data.length, (_, n, total) => update(0.8 + 0.2 * n / total, 'Reading back'))
      check(await digest(readback) === image.sha256, `Installation stopped: readback check failed for ${image.name}`)
    }
    progress(99, 'Verification passed. Resetting device…')
    return true
  } finally {
    await loader.after('hard_reset')
  }
}
