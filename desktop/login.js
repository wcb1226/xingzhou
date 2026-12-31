const form=document.querySelector('form'), submit=form.querySelector('button'), notice=document.querySelector('#notice')
const messages={memory:'此账号未开通本机记忆。取消勾选即可正常登录。',site:'这台电脑还没有完成组织配置，请联系 IT 登记设备。',denied:'账号、密码或设备授权未通过，请核对。',network:'暂时无法连接组织服务，请检查网络后重试。',version:'客户端与组织服务版本不同，请联系 IT 更新。',environment:'工作环境加载失败，请联系 IT 核对安装文件。'}
window.xingzhou.login().then(code=>{
  notice.textContent=messages[code]??''
  submit.disabled=code!=='ready'
}).catch(()=>{notice.textContent='无法读取组织配置，请重新打开星舟，或联系 IT。'})
form.onsubmit=async event=>{
  event.preventDefault()
  if(submit.disabled)return
  submit.disabled=true
  notice.textContent='正在打开个人工作空间…'
  const call=window.xingzhou.login(form.elements.namedItem('name').value,form.elements.password.value,form.elements.memory.checked)
  form.elements.password.value=''
  const code=await call.catch(()=> 'network')
  notice.textContent=messages[code]??''
  if(code!=='ok'){
    if(code==='memory')form.elements.memory.focus()
    else form.elements.password.focus()
    submit.disabled=false
  }
}
