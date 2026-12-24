import test from 'node:test'
import assert from 'node:assert/strict'
import {S,profile,checkProfile} from '../v2-format.js'
import {quantize,crop} from '../v2-cover.js'
import {finishUpdate} from '../v2-device.js'
test('RGB565 小端、预览量化、裁剪、PRF2 开机选项及损坏检测',()=>{
  const pixels=new Uint8ClampedArray([255,0,0,255,0,255,0,255,0,0,255,255,7,3,7,255])
  assert.deepEqual([...quantize(pixels)],[0,248,224,7,31,0,0,0])
  assert.deepEqual([...pixels.slice(-4)],[0,0,0,255])
  assert.deepEqual(crop(640,320,240,320,{scale:100,cx:50,cy:50}),[200,0,240,320])
  for(const show of [true,false]) {
    const d=profile(new Uint8Array(153600),show)
    checkProfile(d);assert.equal(d.length,S+153600);assert.equal(d[6],Number(show))
    d[S]++;assert.throws(()=>checkProfile(d))
  }
})
test('更新后等待新的启动日志',async()=>{
  const events=[]
  let reply='HSK1 loaded. Free=100000'
  const transport={flushInput(){reply='';events.push('flush')},setDTR(v){events.push(['DTR',v])},
    setRTS(v){events.push(['RTS',v]);if(!v) reply='HSK1 loaded. Free=222222'},peek:()=>new TextEncoder().encode(reply)}
  assert.equal(await finishUpdate(transport),true)
  assert.deepEqual(events,['flush',['DTR',false],['RTS',true],['RTS',false]])
})
