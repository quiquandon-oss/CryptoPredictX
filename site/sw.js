// Shows the messages of the alert program. It stores nothing and reads nothing.
self.addEventListener("push",e=>{
 let m={};try{m=e.data.json();}catch(x){}
 e.waitUntil(self.registration.showNotification(String(m.title||"CryptoPredict X"),{body:String(m.body||"Open the app."),tag:typeof m.tag==="string"?m.tag:undefined,icon:"icons/icon-192.png",badge:"icons/icon-96.png"}));
});
self.addEventListener("notificationclick",e=>{
 e.notification.close();
 e.waitUntil(clients.matchAll({type:"window",includeUncontrolled:true}).then(a=>a.length?a[0].navigate("./#plan").then(c=>c?.focus()):clients.openWindow("./#plan")));
});
