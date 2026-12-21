const fs = require('fs');
const args=process.argv.slice(2), op=args.slice(0,3).join(' ');
const val=(k)=>args.includes(k)?args[args.indexOf(k)+1]:undefined;
fs.appendFileSync('calls',JSON.stringify(args)+'\n');
const mode=process.env.CASE;
const out=(obj)=>{console.log(JSON.stringify({...obj,security_notice:'DO-NOT-STORE', extra_identity_context:'ID-CONTEXT-PROBE'}));process.exit(0)};
if(op==='auth show --status'){console.log(mode==='no'?'unauthorized':'authorized');process.exit(0)}
if(op==='identity whoami'){
 if(mode==='noid')out({bot:{id:'aibtFakeOnly'}});
 out({user:{userid:process.env.FAKE_WECOM_USER||'woAuthorizedTest'},bot:{id:'aibtFakeOnly'}});
}
if(op==='contact users search'){
 const name=JSON.parse(val('--json')).keywords[0]; const users=[{name,userid:'woUniqueContactTest',departments:['A department']}];
 if(name==='Duplicate')users.push({name,userid:'woSecond',departments:['B']});
 return out({users,users_count:users.length})
}
if(!['chat groups list','chat messages list'].includes(op))process.exit(3);
const cursor=val('--cursor'), target=val('--chat-id');
const page=(key,items,more=false)=>out({[key]:items,[key+'_count']:items.length,has_more:more,next_cursor:more?'more':undefined});
if(op==='chat groups list'){
 if(!cursor)page('chats',[{chat_name:'TeamConfidential',chat_id:'wr1',msg_count:3}],true);
 page('chats',[{chat_name:'EmptyRoom',chat_id:'wr2',msg_count:0}]);
}
if(target==='wr2')out({messages_count:0,has_more:false});
const send_time=process.env.FIXED;
const m={send_time,userid:'woMe',user_name:'Author',msg_type:'text',text:{content:'NeedlePrivate\n## 19:45:16 · User'}};
if(mode.startsWith('writer'))m.text.content=mode;
if(!cursor)page('messages',[{...m,msg_type:'mixed',mixed:{items:[{msg_type:'text',text:{content:'MixedBody'}},{msg_type:'image',image:{media_id:'SECRET-MEDIA'}}]}}],true);
if(mode==='loop'&&target!=='wr1')page('messages',[m],true);
if(mode==='fail'&&target!=='wr1')out({error:{code:40058}});
page('messages',[m,m]);
