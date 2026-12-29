// Test only: this machine has no IPv6, so IPv6 sockets become idle IPv4 ones on 127.0.0.2
const d=require("dgram"),real=d.createSocket;
d.createSocket=(o,cb)=>{const t=typeof o==="string"?{type:o}:{...o};if(t.type!=="udp6"){const s=real(o,cb),m=s.setMulticastInterface.bind(s);s.setMulticastInterface=a=>{try{m(a)}catch(e){if(e.code!=="ENOPROTOOPT")throw e}};return s}
 delete t.ipv6Only;const s=real({...t,type:"udp4"},cb),b=s.bind.bind(s);
 let want=0;const ad=s.address.bind(s);s.address=()=>({...ad(),port:want||ad().port,address:"::",family:"IPv6"});
 s.bind=(p,...r)=>{want=typeof p==="object"?p.port:p;return b({port:0,address:"127.0.0.2"},...r.filter(x=>typeof x==="function"))};
 s.addMembership=s.setMulticastInterface=s.dropMembership=()=>{};s.send=(...a)=>{const f=a.at(-1);if(typeof f==="function")setImmediate(f,null,0)};return s};
require("module").syncBuiltinESMExports();
