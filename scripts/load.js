import http from 'k6/http'
import {check,sleep} from 'k6'
import {Counter} from 'k6/metrics'
const a=new Counter("api1")
const b=new Counter("api2")
export const options={vus:4,duration:'10s',thresholds:{http_req_failed:['rate<0.01'],api1:['count>0'],api2:['count>0']}}
export default function(){
 const r=http.get('http://balance:8080/api/health')
 check(r,{'HTTP 200':res=>res.status===200})
 if(r.status===200){
   const id=r.json().node
   if(id.startsWith("api1-"))a.add(1)
   if(id.startsWith("api2-"))b.add(1)
 }
 sleep(.08)
}
