  // Electron strips Origin on the app protocol. Use DSH's main-frame authentication
  // and let the existing Host enforce its cookie, origin, member, and operation policy.
  ipcMain.handle('xz:panel',async (event,route,body)=>{
    assertDesktopSender(event,['app'])
    if(event.sender!==mainWindow?.webContents||event.senderFrame!==event.sender.mainFrame||
       !backend.host||!hostUrl||!hostCookie||
       !['/xingzhou-panel','/xz-transcript','/dsh-memory/rpc/list-records','/dsh-memory/rpc/records-delete'].includes(route)||typeof body!=='string'||
       Buffer.byteLength(body)>(route==='/xz-transcript'?512:12000000))throw Error('Invalid desktop panel request')
    const target=new URL(route,hostUrl)
    if(target.hostname!=='127.0.0.1'||target.protocol!=='http:')throw Error('No owned local host')
    const response=await fetch(target,{method:'POST',headers:{origin:target.origin,
      cookie:hostCookie,'x-xz-panel':'1','content-type':'application/json'},
      body,redirect:'error',cache:'no-store'})
    const until=response.headers.get('x-xz-memory-until')
    return [await response.text(),{status:response.status,headers:until?{'X-XZ-Memory-Until':until}:{}}]
  })
