// The building counts in post.md (drawn shapes only, as on the page): a 2 x 2 km square around Venice, on the first day of each month.
// Usage: node docs/blog/venice.mjs
import { openSync, readSync } from 'node:fs';
import { Reader } from '../../web/reader.js';
const KY=1/111.32, x=-118.469,y=33.99,h=KY,w=KY/Math.cos(y*Math.PI/180);
const fd=openSync(new URL('../../data/la/f2.mtm', import.meta.url));
const r=new Reader(async(a,b)=>{const u=new Uint8Array(b-a);return u.subarray(0,readSync(fd,u,0,b-a,a));});
let o=[];for(let m=0;m<=40;m++){const d=new Date(Date.UTC(2014,m,1));const {rows}=await r.view([x-w,y-h,x+w,y+h],d/1000);o.push(d.toISOString().slice(0,7)+':'+rows.filter(q=>(q.type===3||q.type===6)&&(q.tags.building??'no')!=='no').length);}console.log(o.join(' '));
