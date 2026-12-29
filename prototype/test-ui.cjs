// Exercise the state transitions and render paths without a browser or real graphics.
const fs=require('node:fs'),assert=require('node:assert/strict');
const html=fs.readFileSync(__dirname+'/SYRINX.html','utf8');
const js=html.split('<script>')[1].split('</script>')[0];
const elements={}, noop=()=>{};
const context=new Proxy({},{get:()=>()=>({addColorStop:noop})});
function el(k){return elements[k]??={innerHTML:'',scrollIntoView:noop,focus:noop,getContext:()=>context,showModal(){this.open=true},close(){this.open=false},insertAdjacentHTML(p,s){this.innerHTML+=s},querySelector:el}}
const doc={getElementById:el,querySelector:el,addEventListener:noop};
const test=new Function('document','window','setInterval','assert',js+`
assert.match($('desktop').innerHTML,/FIRST BOOT/);
reboot();assert.equal(setup,true);
pair();assert.equal(vm().name,'Linux');
openApp('note');
// Inline HTML handlers see document.write before a global named write.
assert.ok($('desktop').innerHTML.includes('oninput="updateNoteText(this.value)"'));
updateNoteText('test <&>');activate(1);openApp('note');
assert.match($('desktop').innerHTML,/test &lt;&amp;&gt;/);
vm().access='Read only';updateNoteText('rejected');assert.equal(shared,'test <&>');
vm().access='Off';render();assert.doesNotMatch($('desktop').innerHTML,/test &lt;/);
vm().access='Edit';openApp('local');updateNoteText('private');activate(0);openApp('local');assert.equal(vm().private,'');
activate(1);home();reboot();assert.equal(current,1);assert.equal(machines[0].paused,true);
activate(0);pause();pause();reboot();assert.equal(current,1);
pause();reboot();assert.equal(setup,true);
sample(0);assert.equal(vm().access,'Off');assert.equal(vm().path,'Home');
openApp('term');vm().draft='hostname';command({preventDefault(){}});assert.match(vm().log,/Linux/);
add();$('name').value='<test>'; $('ram').value='8 GB';$('system').value='Windows';
create({preventDefault(){}});assert.equal(vm().win,true);assert.equal(vm().ram,8);assert.match($('tabs').innerHTML,/&lt;test&gt;/);
shares();$('power').value='Offline';machines.forEach((m,i)=>$('perm'+i).value='Edit');applyShares();assert.equal(canRead(),false);
`);
test(doc,doc,noop,assert);console.log('UI state and simulated render checks passed');
