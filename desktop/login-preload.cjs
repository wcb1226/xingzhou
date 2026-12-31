const {contextBridge,ipcRenderer}=require('electron')
contextBridge.exposeInMainWorld('xingzhou',{login:(name,password,memory)=>ipcRenderer.invoke('xz-login',name,password,memory)})
