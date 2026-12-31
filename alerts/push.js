// Web Push without a library: the message is encrypted for one phone (RFC 8291, aes128gcm) and signed with our own key (RFC 8292, VAPID).
const text=new TextEncoder();
export const b64=b=>btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"");
export const bytes=s=>Uint8Array.from(atob(s.replace(/-/g,"+").replace(/_/g,"/")),c=>c.charCodeAt(0));
const join=(...a)=>{const out=new Uint8Array(a.reduce((n,x)=>n+x.length,0));let i=0;for(const x of a){out.set(x,i);i+=x.length;}return out;};
const EC={name:"ECDH",namedCurve:"P-256"};
async function hkdf(salt,ikm,info,bytesOut){
 const key=await crypto.subtle.importKey("raw",ikm,"HKDF",false,["deriveBits"]);
 return new Uint8Array(await crypto.subtle.deriveBits({name:"HKDF",hash:"SHA-256",salt,info},key,bytesOut*8));
}
const jwk=(pub,d)=>({kty:"EC",crv:"P-256",x:b64(pub.slice(1,33)),y:b64(pub.slice(33,65)),...(d?{d}:{})});
// fixed: only for the test with the example of RFC 8291. In use, the salt and the sender key are new for every message.
export async function encrypt(sub,message,fixed){
 const uaPublic=bytes(sub.keys.p256dh),auth=bytes(sub.keys.auth),salt=fixed?bytes(fixed.salt):crypto.getRandomValues(new Uint8Array(16));
 let asPrivate,asPublic;
 if(fixed){asPublic=bytes(fixed.public);asPrivate=await crypto.subtle.importKey("jwk",jwk(asPublic,fixed.private),EC,false,["deriveBits"]);}
 else{const pair=await crypto.subtle.generateKey(EC,false,["deriveBits"]);asPrivate=pair.privateKey;asPublic=new Uint8Array(await crypto.subtle.exportKey("raw",pair.publicKey));}
 const ua=await crypto.subtle.importKey("raw",uaPublic,EC,false,[]),shared=new Uint8Array(await crypto.subtle.deriveBits({name:"ECDH",public:ua},asPrivate,256));
 const ikm=await hkdf(auth,shared,join(text.encode("WebPush: info\0"),uaPublic,asPublic),32);
 const cek=await hkdf(salt,ikm,text.encode("Content-Encoding: aes128gcm\0"),16),nonce=await hkdf(salt,ikm,text.encode("Content-Encoding: nonce\0"),12);
 const key=await crypto.subtle.importKey("raw",cek,"AES-GCM",false,["encrypt"]);
 const sealed=new Uint8Array(await crypto.subtle.encrypt({name:"AES-GCM",iv:nonce},key,join(text.encode(message),new Uint8Array([2]))));
 return join(salt,new Uint8Array([0,0,16,0,asPublic.length]),asPublic,sealed);
}
// The key pair is made by the alert program itself and kept in its own store: nobody ever types or sees it.
export async function newKeys(){
 const pair=await crypto.subtle.generateKey({name:"ECDSA",namedCurve:"P-256"},true,["sign","verify"]),k=await crypto.subtle.exportKey("jwk",pair.privateKey);
 return{publicKey:b64(new Uint8Array(await crypto.subtle.exportKey("raw",pair.publicKey))),privateKey:k.d};
}
export async function authorization(endpoint,keys,subject,now=Date.now()){
 const part=x=>b64(text.encode(JSON.stringify(x))),head=part({typ:"JWT",alg:"ES256"})+"."+part({aud:new URL(endpoint).origin,exp:Math.floor(now/1000)+12*3600,sub:subject});
 const key=await crypto.subtle.importKey("jwk",jwk(bytes(keys.publicKey),keys.privateKey),{name:"ECDSA",namedCurve:"P-256"},false,["sign"]);
 const sign=await crypto.subtle.sign({name:"ECDSA",hash:"SHA-256"},key,text.encode(head));
 return"vapid t="+head+"."+b64(sign)+", k="+keys.publicKey;
}
// Only the push services of the big browsers. So the program can never be made to call another address.
export const pushAddress=u=>{try{const x=new URL(u);return x.protocol==="https:"&&!x.port&&!x.username&&/(^|\.)(fcm\.googleapis\.com|push\.services\.mozilla\.com|push\.apple\.com|notify\.windows\.com)$/.test(x.hostname);}catch(e){return false;}};
export async function send(sub,message,keys,subject){
 if(!pushAddress(sub.endpoint))return 410;
 const res=await fetch(sub.endpoint,{method:"POST",redirect:"manual",headers:{authorization:await authorization(sub.endpoint,keys,subject),"content-encoding":"aes128gcm","content-type":"application/octet-stream",ttl:"3600",urgency:"high"},body:await encrypt(sub,JSON.stringify(message)),signal:AbortSignal.timeout(10000)});
 return res.status;
}
