"use strict";
const startup=document.getElementById("startup");
const startupTitle=document.getElementById("startup-title");
const startupMessage=document.getElementById("startup-message");
if(location.protocol==="file:"){
  startupTitle.textContent="Uygulamayı yerel olarak başlatın";
  startupMessage.textContent="ZIP dosyasını tamamen çıkarın ve proje klasöründeki Baslat.cmd dosyasını çalıştırın.";
}else{
  startupTitle.textContent="Çalışma alanı açılıyor";
  startupMessage.textContent="Bağlantı kuruluyor ve yerel kayıtlar yükleniyor.";
}
function finishStartup(error){
  if(error){
    startupTitle.textContent="Çalışma alanı açılamadı";
    startupMessage.textContent=location.protocol==="file:"
      ?"ZIP dosyasını tamamen çıkarın ve proje klasöründeki Baslat.cmd dosyasını çalıştırın."
      :"Yerel uygulamayı Baslat.cmd ile açın ve bu sayfayı yenileyin.";
    if(location.protocol==="file:") startupTitle.textContent="Uygulamayı yerel olarak başlatın";
    return;
  }
  startup.hidden=true;
  document.getElementById("workspace-shell").hidden=false;
}
window.addEventListener("error",event=>{
  if(!startup.hidden&&(event.target instanceof HTMLScriptElement||event.error)) finishStartup(true);
},true);

