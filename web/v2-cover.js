import { profile, check, align } from './v2-format.js'

export function quantize(rgba) {
  const bytes=new Uint8Array(rgba.length/2)
  for(let i=0;i<rgba.length;i+=4) {
    const r=rgba[i]>>3, g=rgba[i+1]>>2, b=rgba[i+2]>>3
    bytes[i/2]=(g<<5)|b; bytes[i/2+1]=(r<<3)|(g>>3)
    rgba[i]=(r<<3)|(r>>2); rgba[i+1]=(g<<2)|(g>>4); rgba[i+2]=(b<<3)|(b>>2)
  }
  return bytes
}
export function crop(w,h,width,height,{cx,cy,scale}) {
  const ratio=Math.max(width/w,height/h)*scale/100
  const sw=width/ratio, sh=height/ratio
  return [(w-sw)*cx/100,(h-sh)*cy/100,sw,sh]
}

export function editor(onChange) {
  const $=id=>document.getElementById(id), ctx=$('canvas').getContext('2d',{willReadFrequently:true})
  const base=new Image(), details=new Image(), controls=['cx','cy','scale']
  let loaded=false, packet=null, photo=null, pending=null, error=''
  function render() {
    packet=null
    onChange(false)
    $('nativeName').disabled=!$('showNative').checked
    $('chineseName').disabled=!$('showChinese').checked
    $('removePhoto').disabled=!(photo || pending || error)
    $('scaleValue').value=$('scale').value+'%'
    for(const id of controls) $(id).disabled=!photo
    if(!loaded) return
    const issues=[]
    if(error || pending) issues.push(error || 'Loading photo…')
    ctx.drawImage(base,0,0)
    if(photo) {
      const focus={cx:+$('cx').value,cy:+$('cy').value,scale:+$('scale').value}
      ctx.drawImage(photo,...crop(photo.width,photo.height,112,141,focus),64,85,112,141)
    } else ctx.drawImage(details,64,85,112,141,64,85,112,141)

    function name(id,hint) {
      const input=$(id)
      if(input.disabled) return ''
      const text=input.value.trim().replace(/\s+/gu,' ')
      if(!text) issues.push(`Enter your ${hint}.`)
      return text
    }
    const native=name('nativeName','name in your language'), chinese=name('chineseName','Chinese name')
    ctx.fillStyle='#0c243d';ctx.textAlign='center';ctx.textBaseline='middle'
    const font='system-ui,"Microsoft YaHei",sans-serif'
    let lines=[]
    if(native && chinese && native==='Alex Lee') {
      ctx.drawImage(details,85,241,70,21,85,241,70,21)
    } else if(native) {
      ctx.direction=getComputedStyle($('nativeName')).direction
      const width=text=>ctx.measureText(text).width
      for(let size=15;size>=13;size--) {
        ctx.font=`400 ${size}px ${font}`
        if(width(native)<=214) {lines=[native];break}
      }
      if(!lines.length) {
        const words=native.split(' ')
        let best=Infinity
        for(let i=1;i<words.length;i++) {
          const pair=[words.slice(0,i).join(' '),words.slice(i).join(' ')]
          const longest=Math.max(...pair.map(width))
          if(longest<=214 && longest<best) {lines=pair;best=longest}
        }
        if(!lines.length) issues.push('Your name in your language is too long. Shorten it or add spaces.')
      }
      const center=chinese?251:266
      lines.forEach((line,i)=>ctx.fillText(line,120,center+(2*i+1-lines.length)*9))
    }
    if(native && chinese==='李明' && lines.length<2) {
      ctx.drawImage(details,78,267,84,32,78,267,84,32)
    } else if(chinese) {
      ctx.direction='ltr'
      for(let size=26;size>=16;size--) {
        ctx.font=`700 ${size}px ${font}`
        if(ctx.measureText(chinese).width<=214) break
      }
      if(ctx.measureText(chinese).width>214) issues.push('Your Chinese name is too long. Please shorten it.')
      else ctx.fillText(chinese,120,lines.length===2?288:native?283:266)
    }
    const image=ctx.getImageData(0,0,240,320), data=quantize(image.data)
    ctx.putImageData(image,0,0)
    try {
      const result=profile(data,true,null), size=align(result.byteLength)
      check(size<=256*1024,'The cover is too large for the profile partition.')
      $('coverBudget').textContent=`Static package: ${result.byteLength.toLocaleString('en-US')} bytes · Sectors used: ${size/1024} / 256 KiB · ${256-size/1024} KiB free`
      if(!issues.length) packet=result
    } catch(e) {issues.push(e.message)}
    $('coverError').textContent=issues.join(' ')
    onChange(!!packet)
  }
  function clearPhoto() {
    photo?.close(); photo=null; pending=null; error=''
    $('avatar').value=''
    for(const id of controls) $(id).value=$(id).defaultValue
    render()
  }
  $('avatar').onchange=async()=>{
    const file=$('avatar').files[0]
    if(!file) return clearPhoto()
    pending=file; error=''; render()
    try {
      check(['image/png','image/jpeg','image/webp'].includes(file.type),'Unsupported image format.')
      const image=await createImageBitmap(file)
      if(pending!==file) {image.close();return}
      photo?.close(); photo=image
      for(const id of controls) $(id).value=$(id).defaultValue
    } catch {
      if(pending!==file) return
      error='Could not load the photo. Choose a PNG, JPEG or WebP image.'
    }
    pending=null;render()
  }
  $('removePhoto').onclick=clearPhoto
  $('coverForm').onsubmit=event=>event.preventDefault()
  for(const id of [...controls,'nativeName','chineseName','showNative','showChinese']) {
    $(id).oninput=()=>{
      if(photo && (id==='cx' || id==='cy') && +$('scale').value===100) {
        const fillsHeight=photo.width*141>=photo.height*112
        const fillsWidth=photo.width*141<=photo.height*112
        if(id==='cy'?fillsHeight:fillsWidth) $('scale').value=$('scale').defaultValue
      }
      render()
    }
  }
  render()
  base.src='badge-base.png'; details.src='badge-details.png'
  Promise.all([document.fonts.ready,base.decode(),details.decode()]).then(()=>{
    loaded=true;render()
  },()=>{$('coverError').textContent='Could not load the badge images. Restart the local server and refresh this page.'})
  return ()=>{check(packet,'Preview your cover first.');return packet.slice()}
}
