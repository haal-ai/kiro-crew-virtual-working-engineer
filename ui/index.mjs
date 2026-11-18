import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useAppApi, useAppInfo, useNavigate } from '@kirocrew/app-sdk';
const h = React.createElement;
const BASE = '/api/apps/virtual-working-engineer';
const host = window.__kirocrew_modules?.['@kirocrew/ui'] || {};

const CSS="\n.vwe{--va:var(--accent,#7c3aed);max-width:1180px;margin:auto;padding:24px;color:var(--text);font-family:inherit}.vwe *{box-sizing:border-box}.vwe button,.vwe input,.vwe textarea,.vwe select{font:inherit}.vwe button{cursor:pointer}.vwe button:disabled{opacity:.5;cursor:default}.vwe :focus-visible{outline:2px solid var(--va);outline-offset:3px}.vwe h1{font-size:22px;letter-spacing:-.7px;margin:0}.vwe h2{font-size:17px;margin:0 0 10px}.vwe h3{font-size:13px;margin:0}.vwe-small{font-size:12px;color:var(--muted);line-height:1.65}.vwe-header,.vwe-row{display:flex;align-items:center;justify-content:space-between;gap:12px}.vwe-header{margin-bottom:22px}.vwe-brand{display:flex;align-items:center;gap:12px}.vwe-symbol{display:grid;place-items:center;border-radius:14px;width:44px;height:44px;background:var(--accent-subtle,var(--card));color:var(--va)}.vwe-pill{display:inline-flex;border:1px solid var(--border);border-radius:99px;padding:4px 9px;background:var(--card);color:var(--muted);font-size:10px}.vwe-btn{display:inline-flex;gap:7px;align-items:center;justify-content:center;border:1px solid var(--border);border-radius:99px;padding:9px 15px;background:var(--card);color:var(--text);font-size:12px;white-space:nowrap}.vwe-btn.primary{background:var(--va);border-color:var(--va);color:var(--accent-fg,#fff)}.vwe-btn.quiet{background:transparent;padding:6px 10px}.vwe-hero{position:relative;overflow:hidden;padding:25px;border:1px solid var(--border);border-radius:20px;background:linear-gradient(120deg,var(--accent-subtle,var(--card)),var(--card));color:var(--text)}.vwe-hero:after{content:\"\";position:absolute;right:-150px;top:-170px;width:280px;height:280px;border:40px solid var(--va);border-radius:50%;opacity:.06;pointer-events:none}.vwe-kicker{font-size:10px;font-weight:650;letter-spacing:1.7px;text-transform:uppercase;color:var(--va);margin-bottom:10px}.vwe-hero h2{font-size:26px;letter-spacing:-.8px}.vwe-hero p{margin:6px 0 19px;max-width:680px;font-size:13px;line-height:1.6;color:var(--muted)}.vwe-prompt{display:flex;align-items:center;gap:9px;padding:10px 12px;border:1px solid var(--border);border-radius:15px;background:var(--bg);color:var(--text);position:relative;z-index:1}.vwe-prompt textarea,.vwe-prompt input{width:100%;resize:vertical;min-height:40px;border:0;background:transparent;color:var(--text);font-size:13px;padding:8px;line-height:1.45}.vwe-mic{flex:none;width:38px;height:38px;border:1px solid var(--border);border-radius:50%;background:var(--card);color:var(--va);display:grid;place-items:center}.vwe-mic.live{background:var(--danger-subtle,var(--card));color:var(--danger)}.vwe-shortcuts{display:flex;gap:8px;flex-wrap:wrap;margin-top:13px}.vwe-tabs{display:flex;gap:20px;border-bottom:1px solid var(--border);margin:19px 0}.vwe-tab{border:0;border-bottom:2px solid transparent;padding:11px 1px;background:transparent;color:var(--muted);font-size:12px}.vwe-tab.active{border-color:var(--va);color:var(--text);font-weight:650}.vwe-layout{display:grid;grid-template-columns:minmax(0,1fr) 260px;gap:20px}.vwe-card{border:1px solid var(--border);border-radius:15px;padding:18px;background:var(--card);color:var(--text)}.vwe-side{display:flex;flex-direction:column;gap:14px}.vwe-source{display:flex;align-items:center;gap:10px;margin:14px 0}.vwe-source .vwe-icon{display:grid;place-items:center;width:31px;height:31px;border-radius:9px;color:var(--va);background:var(--accent-subtle,var(--bg))}.vwe-source p{margin:2px 0 0}.vwe-source input{margin-left:auto;accent-color:var(--va)}.vwe-divider{border-top:1px solid var(--border);margin:16px 0}.vwe-field{display:flex;align-items:center;gap:10px;margin:12px 0;font-size:12px}.vwe-field label{flex:1;color:var(--muted)}.vwe-field select,.vwe-explore select{border:1px solid var(--border);border-radius:9px;padding:7px;background:var(--bg);color:var(--text);font-size:12px}.vwe-answer{font-size:13px;line-height:1.8;overflow-wrap:anywhere}.vwe-answer p{margin:0 0 12px}.vwe-answer a,.vwe-link{color:var(--va);text-decoration:none}.vwe-link:hover{ text-decoration:underline}.vwe-copy{border:0;background:transparent;color:var(--muted);font-size:11px}.vwe-empty{padding:40px 18px;text-align:center}.vwe-empty svg{color:var(--va);margin-bottom:14px}.vwe-empty p{max-width:440px;margin:8px auto 18px;font-size:12px;line-height:1.65;color:var(--muted)}.vwe-status{font-size:12px;display:flex;align-items:center;gap:8px;margin:14px 0;color:var(--muted)}.vwe-dot{width:7px;height:7px;border-radius:50%;background:var(--va)}.vwe-warning{border:1px solid var(--border);border-left:3px solid var(--danger,var(--va));border-radius:10px;padding:12px 14px;background:var(--card);color:var(--text);font-size:12px;line-height:1.6;margin:12px 0;white-space:pre-wrap}.vwe-explore{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:14px}.vwe-item{border-top:1px solid var(--border);padding:15px 0}.vwe-item:first-child{border-top:0}.vwe-item-title{font-size:13px;font-weight:600;line-height:1.55;overflow-wrap:anywhere}.vwe-item p{font-size:12px;color:var(--muted);line-height:1.6;margin:6px 0;white-space:pre-wrap;overflow-wrap:anywhere}.vwe-actions{display:flex;gap:7px;flex-wrap:wrap;margin-top:9px}.vwe-group{margin-bottom:18px}.vwe-group-label{font-size:11px;font-weight:600;text-transform:capitalize;color:var(--muted);padding:8px 0}.vwe-history{width:100%;text-align:left;background:transparent;color:var(--text);border:0;border-top:1px solid var(--border);padding:16px 4px}.vwe-history:hover{background:var(--accent-subtle,var(--bg))}.vwe-history:first-child{border-top:0}.vwe-foot{font-size:10px;color:var(--muted);text-align:center;margin-top:18px}\n@media(max-width:780px){.vwe{padding:16px}.vwe-layout{grid-template-columns:1fr}.vwe-side{order:2;display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}.vwe-hero h2{font-size:23px}.vwe h1{font-size:18px}}@media(max-width:540px){.vwe-side{display:flex}.vwe-prompt{flex-wrap:wrap}.vwe-prompt textarea{flex:1;min-width:160px}.vwe-tabs{gap:17px}.vwe-header .vwe-pill{display:none}.vwe-hero{padding:18px}}\n";

function Icon({ name = 'brief', size = 20 }) {
  const paths = {
    brief: ['M4 6h16v14H4z','M8 6V3h8v3','M8 11h8','M8 15h5'],
    mail: ['M3 5h18v14H3z','m3 6 9 7 9-7'],
    calendar: ['M4 5h16v16H4z','M8 2v6','M16 2v6','M4 10h16'],
    teams: ['M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2','M17 4a4 4 0 0 1 0 8','M22 21v-2a4 4 0 0 0-3-3.87'],
    files: ['M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z','M14 2v6h6','M8 13h8','M8 17h5'],
    mic: ['M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z','M5 10v2a7 7 0 0 0 14 0v-2','M12 19v3','M8 22h8'],
    arrow: ['M5 12h14','m13 6 6 6-6 6'],
    search: ['m21 21-5-5']
  };
  const children = (paths[name] || paths.brief).map((d, i) => h('path', { key:i, d }));
  if (name === 'search') children.unshift(h('circle', { key:'c', cx:10, cy:10, r:7 }));
  if (name === 'teams') children.unshift(h('circle', { key:'c', cx:9, cy:7, r:4 }));
  return h('svg', { width:size, height:size, viewBox:'0 0 24 24', fill:'none', stroke:'currentColor', strokeWidth:1.6, strokeLinecap:'round', strokeLinejoin:'round', 'aria-hidden':true }, children);
}
const Button = ({ children, primary, quiet, ...props }) => h('button', { type:'button', className:'vwe-btn' + (primary?' primary':'') + (quiet?' quiet':''), ...props }, children);
const isActive = j => j && ['queued','running'].includes(j.status);
const COVERAGE_MODES=[['off','Handle in Teams'],['mentions','Mentions of me'],['brief','Include in brief']];
const teamMode=(settings,id)=>settings.team_rules?.find(rule=>rule.team_id===id)?.mode || ((settings.team_ids || []).includes(id)?'brief':'off');
const teamName=(settings,id,names={})=>settings.team_rules?.find(rule=>rule.team_id===id)?.name || settings.channel_rules?.find(rule=>rule.team_id===id)?.team_name || names[id] || 'Selected team';
const coverageOperation=operation=>['teams_list','teams_channels','teams_channel_messages'].includes(operation);
const chatOperation=operation=>['teams_chats','teams_chat','teams_chat_messages','chat_leave_review'].includes(operation);
const jobTab=job=>job?.kind==='chat_leave' || chatOperation(job?.operation)?'chats':['meeting_response','meeting_batch'].includes(job?.kind) || job?.operation==='meeting_triage'?'meetings':['email_cleanup','email_action'].includes(job?.kind) || job?.operation==='email_triage'?'email':job?.kind==='brief'?'brief':job?.kind==='operation' && coverageOperation(job.operation)?'coverage':'explore';
const savedViewJob=(view,jobs)=>view==='chats'?jobs.find(job=>isActive(job) && jobTab(job)==='chats') || jobs.find(job=>job.operation==='teams_chats') || jobs.find(job=>jobTab(job)==='chats'):view==='meetings'?jobs.find(job=>job.operation==='meeting_triage') || jobs.find(job=>['meeting_response','meeting_batch'].includes(job.kind)):view==='email'?jobs.find(job=>job.operation==='email_triage') || jobs.find(job=>job.kind==='email_cleanup'):view==='coverage'?jobs.find(job=>job.operation==='teams_list') || jobs.find(job=>coverageOperation(job.operation)):view==='brief'?jobs.find(job=>job.kind==='brief'):view==='explore'?jobs.find(job=>job.kind!=='rewrite' && jobTab(job)==='explore'):null;
const teamsInventory=job=>{const source=job?.operation==='teams_list' && job?.result?.sources?.find(value=>value.operation==='teams_list' && !value.error);return Array.isArray(source?.data?.value)?{job_id:job.id,data:source.data,input:source.input || {top:30}}:null;};
const chatsInventory=job=>{const source=job?.operation==='teams_chats' && job?.result?.sources?.find(value=>value.operation==='teams_chats' && !value.error);return Array.isArray(source?.data?.value)?{job_id:job.id,data:source.data,input:source.input || {top:30,page:1}}:null;};
const chatMode=(settings,id)=>settings.chat_rules?.find(rule=>rule.chat_id===id)?.mode || ((settings.chat_ids || []).includes(id)?'brief':'off');
const chatMemberNames=chat=>(chat.members || chat.participants || []).map(member=>member.displayName || member.emailAddress?.name || member.email).filter(Boolean).join(', ');
const chatName=chat=>chat.topic || chat.name || chatMemberNames(chat) || 'Chat '+String(chat.id || chat.chat_id || '').slice(0,50);
function parseChatReference(value) {
  const raw=String(value || '').trim();
  let id=raw;
  if(raw.startsWith('https://')){let url;try{url=new URL(raw);}catch{throw new Error('Paste a Teams chat link or its chat ID.');}if(url.hostname!=='teams.microsoft.com' || url.port || url.username || url.password || !url.pathname.startsWith('/l/chat/'))throw new Error('Use a chat link from teams.microsoft.com.');try{id=decodeURIComponent(url.pathname.slice('/l/chat/'.length).split('/')[0]);}catch{throw new Error('This Teams chat link is incomplete.');}}
  if(id.length>512 || !/^19:[A-Za-z0-9_.:@-]+$/.test(id))throw new Error('Paste a Teams chat link or its chat ID beginning with 19:.');
  return id;
}
const chatLeaveData=job=>job?.operation==='chat_leave_review' && job.status==='completed'?job.result?.sources?.find(source=>source.operation==='chat_leave_review' && !source.error)?.data:null;
const chatLeaveSignature=job=>JSON.stringify({id:job?.id,status:job?.status,review:chatLeaveData(job)});
const confirmedChatLeave=job=>job?.result?.chat_leave?.left===true && job.result.chat_leave.status==='left' && typeof job.result.chat_leave.chat_id==='string' && job.result.chat_leave.chat_id===(job.chat_id || job.result.chat_leave.chat_id);
const chatWasLeft=(jobs,id,memberships=[])=>jobs.some(job=>{
  if((job.chat_id || job.result?.chat_leave?.chat_id)!==id || !confirmedChatLeave(job))return false;
  const leftAt=new Date(job.updated_at || job.created_at).getTime();
  return !Number.isFinite(leftAt) || !memberships.some(proof=>proof.chat_id===id && typeof proof.review_id==='string' && new Date(proof.checked_at).getTime()>leftAt);
});
const teamPatch=(_settings,id,name,mode)=>({team_rule:{team_id:id,name,mode}});
const channelPatch=(_settings,teamId,channelId,name,displayTeam,mode)=>mode==='inherit'?{remove_channel_rule:{team_id:teamId,channel_id:channelId}}:{channel_rule:{team_id:teamId,channel_id:channelId,name,team_name:displayTeam,mode}};
function humanError(error) {
  const message=String(error?.message || error || 'Could not save your choices.');
  try{const start=message.indexOf('{'),end=message.lastIndexOf('}');if(start>=0 && end>start){const value=JSON.parse(message.slice(start,end+1));const detail=typeof value.error==='string'?value.error:value.error?.message || value.message;if(typeof detail==='string' && detail.trim())return detail;}}catch{ /* Use the readable message below. */ }
  return message.replace(/^API\s+\d{3}\s*[:\-]?\s*/i,'').trim() || 'Could not save your choices.';
}
function SettingsSaveStatus({state,onRetry,disabled}) {
  if(!state || state.status==='idle')return null;
  return h('div',{role:state.status==='failed'?'alert':'status',className:state.status==='failed'?'vwe-warning':'vwe-small',style:{margin:'8px 0'}},
    state.status==='saving'?'Saving '+state.label+'…':state.status==='saved'?'Saved: '+state.label+'.':'Not saved: '+state.label+'. '+state.error,
    state.status==='failed'?h('div',{className:'vwe-actions'},h(Button,{quiet:true,disabled,onClick:onRetry},'Retry save')):null);
}
function CoverageSelect({label,value,onChange,disabled,inherited}) {
  return h('label',{className:'vwe-field',style:{flexWrap:'wrap'}},h('span',{className:'vwe-small',style:{flex:1,minWidth:100}},label),h('select',{'aria-label':label,value,disabled,onChange:e=>onChange(e.target.value),style:{maxWidth:'100%',border:'1px solid var(--border)',borderRadius:9,padding:7,background:'var(--bg)',color:'var(--text)'}},
    inherited?h('option',{value:'inherit'},'Use team setting ('+(COVERAGE_MODES.find(([mode])=>mode===inherited)?.[1] || '')+')'):null,
    COVERAGE_MODES.map(([mode,title])=>h('option',{key:mode,value:mode},title))));
}
function TeamsCoverage({settings,save,run,disabled,teamNames,saveState,retrySave,inventory}) {
  const savedTeams=[...(settings.team_rules || []),...(settings.team_ids || []).filter(id=>!settings.team_rules?.some(rule=>rule.team_id===id)).map(id=>({team_id:id,name:teamName(settings,id,teamNames),mode:'brief'}))];
  const available=inventory?.data?.value || [],availableIds=new Set(available.map(team=>team.id));
  const teams=[...available.filter(team=>team.id).map(team=>({team_id:team.id,name:team.displayName || team.name || teamName(settings,team.id,teamNames),mode:teamMode(settings,team.id)})),...savedTeams.filter(team=>!availableIds.has(team.team_id))];
  const channels=settings.channel_rules || [];
  const counts=COVERAGE_MODES.slice(1).map(([mode,label])=>{const n=teams.filter(rule=>rule.mode===mode).length+channels.filter(rule=>rule.mode===mode).length;return n?n+' '+(n===1?'selection':'selections')+' · '+label.toLowerCase():'';}).filter(Boolean);
  return h('section',{className:'vwe-card',style:{marginBottom:18}},
    h('div',{className:'vwe-row',style:{flexWrap:'wrap'}},h('h2',null,'Teams coverage'),h(Button,{primary:true,disabled,onClick:()=>run({kind:'operation',operation:'teams_list',input:{top:30}})},h(Icon,{name:'teams',size:15}),'Browse teams')),
    h('p',{className:'vwe-small'},'Saved choices: '+savedTeams.length+' teams · '+channels.length+' channel overrides'),
    inventory?h('p',{className:'vwe-small'},'Available teams: '+available.length+(inventory.input.page>1 || inventory.data.next_page?' on this page':'')):null,
    h(SettingsSaveStatus,{state:saveState,onRetry:retrySave,disabled}),
    h('p',{className:'vwe-small'},'Choose a default for each team, then make exceptions for individual channels. Changes save automatically.'),
    h('p',{className:'vwe-small'},'Handle in Teams leaves a channel out. Mentions of me includes messages that mention you. Include in brief keeps you informed even without a mention.'),
    h('p',{className:'vwe-small'},'Teams without a selection stay in Teams.'),
    settings.sources && !settings.sources.includes('teams')?h('p',{className:'vwe-small'},'Teams is switched off in Your brief sources. Switch it on to use these choices in your brief.'):null,
    counts.length?h('p',{className:'vwe-small'},counts.join(' · ')):null,
    teams.length?h('div',{className:'vwe-group'},h('h3',null,'Team defaults'),teams.map(rule=>h('article',{className:'vwe-item',key:rule.team_id},h('div',{className:'vwe-row',style:{flexWrap:'wrap'}},h('div',{className:'vwe-item-title'},rule.name || teamName(settings,rule.team_id,teamNames)),h(Button,{quiet:true,disabled,onClick:()=>run({kind:'operation',operation:'teams_channels',input:{team_id:rule.team_id,top:30}},{teamId:rule.team_id,teamName:rule.name})},'Browse channels')),
      h(CoverageSelect,{label:'Default for '+(rule.name || 'this team'),value:rule.mode,disabled,onChange:mode=>save(teamPatch(settings,rule.team_id,rule.name || teamName(settings,rule.team_id,teamNames),mode))})))):null,
    channels.length?h('div',{className:'vwe-group'},h('h3',null,'Channel exceptions'),channels.map(rule=>h('article',{className:'vwe-item',key:rule.team_id+':'+rule.channel_id},h('div',{className:'vwe-item-title'},rule.name || 'Selected channel'),h('p',{className:'vwe-small'},rule.team_name || teamName(settings,rule.team_id,teamNames)),
      h(CoverageSelect,{label:'Coverage for '+(rule.name || 'this channel'),value:rule.mode,inherited:teamMode(settings,rule.team_id),disabled,onChange:mode=>save(channelPatch(settings,rule.team_id,rule.channel_id,rule.name,rule.team_name || teamName(settings,rule.team_id,teamNames),mode),rule.name || 'Channel choice')})))):null,
    inventory && ((inventory.input.page || 1)>1 || inventory.data.next_page)?h('nav',{className:'vwe-actions','aria-label':'Teams pages'},
      (inventory.input.page || 1)>1?h(Button,{quiet:true,disabled,onClick:()=>run({kind:'operation',operation:'teams_list',input:{...inventory.input,page:inventory.input.page-1}})},'Previous teams'):null,
      h('span',{className:'vwe-small',style:{alignSelf:'center'}},'Page '+(inventory.input.page || 1)),
      inventory.data.next_page?h(Button,{quiet:true,disabled,onClick:()=>run({kind:'operation',operation:'teams_list',input:{...inventory.input,page:inventory.data.next_page}})},'Next teams'):null):null,
    (inventory?.data?._content_notes || []).map((note,i)=>h('p',{className:'vwe-small',key:i},note)),
    !teams.length && !channels.length?h('p',{className:'vwe-small'},'Browse your teams to choose the channels you want VWE to follow.'):null);
}
function ChatReceipt({job,historical=false}) {
  if(!job)return null;
  const receipt=job.result?.chat_leave;
  return h('div',{className:job.status==='failed'?'vwe-warning':'vwe-small',role:job.status==='failed'?'alert':'status'},
    confirmedChatLeave(job)?historical?'A previous leave was recorded. Your chat membership has since been verified again.':'You left this chat.'+(job.status==='failed'?' A local update needs attention: '+(job.error || 'Review your saved chat choices.'):' It is no longer included in your brief.'):isActive(job)?'Leaving this chat… You can leave this page and return.':job.status==='failed'?'Could not confirm leaving this chat. '+(job.error || receipt?.error || 'Review the chat again before retrying.'):'Leaving this chat was not confirmed. '+(receipt?.message || 'Check Teams and review the chat again before trying again.'));
}
function ChatsCoverage({settings,save,run,disabled,saveState,retrySave,inventory,detail,leaves,memberships,api,onError,reference,onReference,onResolve}) {
  const available=inventory?.data?.value || [],metadata=detail?.id?[detail]:[];
  const saved=[...(settings.chat_rules || []),...(settings.chat_ids || []).filter(id=>!settings.chat_rules?.some(rule=>rule.chat_id===id)).map(id=>({chat_id:id,mode:'brief'}))];
  const names=new Map(saved.map(rule=>[rule.chat_id,rule.name]));
  const discovered=[...available,...metadata].filter(chat=>chat.id),ids=new Set(discovered.map(chat=>chat.id));
  const unique=[...new Map(discovered.map(chat=>[chat.id,chat])).values(),...saved.filter(rule=>!ids.has(rule.chat_id)).map(rule=>({id:rule.chat_id,name:rule.name}))];
  return h('section',{className:'vwe-card',style:{marginBottom:18}},
    h('div',{className:'vwe-row',style:{flexWrap:'wrap'}},h('h2',null,'Chats'),h(Button,{primary:true,disabled,onClick:()=>run({kind:'operation',operation:'teams_chats',input:{top:30,page:1}})},h(Icon,{name:'teams',size:15}),'Browse chats')),
    h('p',{className:'vwe-small'},'Choose the same attention levels for your chats as for Teams channels. Changes save automatically and apply to your next brief.'),
    h('p',{className:'vwe-small'},'Handle in Teams leaves a chat out. Mentions of me follows messages that mention you. Include in brief follows it even without a mention. Unselected chats stay out of your brief.'),
    h('p',{className:'vwe-small'},'Saved choices: '+saved.length+' chats. Leaving a chat is a separate action and always requires your confirmation.'),
    settings.sources && !settings.sources.includes('teams')?h('p',{className:'vwe-small'},'Teams is switched off in Your brief sources. Switch it on to include these chats.'):null,
    h(SettingsSaveStatus,{state:saveState,onRetry:retrySave,disabled}),
    h('div',{className:'vwe-group'},h('h3',null,'Find a specific chat'),h(Dictation,{api,value:reference,onChange:onReference,disabled,placeholder:'Paste a Teams chat link or speak its chat ID',onError}),h('div',{className:'vwe-actions'},h(Button,{quiet:true,disabled:disabled || !reference.trim(),onClick:onResolve},'Find chat'))),
    inventory?h('p',{className:'vwe-small'},'Available chats: '+available.length+' on page '+(inventory.input.page || 1)):null,
    unique.map(chat=>{const name=chat.topic || chat.name || chatMemberNames(chat) || names.get(chat.id) || chatName(chat),left=chatWasLeft(leaves,chat.id,memberships),receipt=leaves.find(job=>job.chat_id===chat.id);return h('article',{className:'vwe-item',key:chat.id},
      h('div',{className:'vwe-item-title'},name),chat.chatType?h('p',{className:'vwe-small'},chat.chatType==='oneOnOne'?'Private chat':chat.chatType==='meeting'?'Meeting chat':chat.chatType==='group'?'Group chat':chat.chatType):null,
      h(CoverageSelect,{label:'Attention for '+name,value:left?'off':chatMode(settings,chat.id),disabled:disabled || left,onChange:mode=>save({chat_rule:{chat_id:chat.id,name:String(name).slice(0,160),mode}},name)}),
      h('div',{className:'vwe-actions'},h(Button,{quiet:true,disabled:disabled || left,onClick:()=>run({kind:'operation',operation:'teams_chat_messages',input:{chat_id:chat.id,top:15}})},'Read chat'),
        safeUrl(chat.webUrl)?h('a',{className:'vwe-link vwe-btn quiet',href:chat.webUrl,target:'_blank',rel:'noopener noreferrer'},'Open in Teams ↗'):null,
        chat.chatType==='group' || !chat.chatType?h(Button,{quiet:true,disabled:disabled || left,onClick:()=>run({kind:'operation',operation:'chat_leave_review',input:{chat_id:chat.id}})},'Review leaving chat'):null,
        left?h(Button,{quiet:true,disabled,onClick:()=>run({kind:'operation',operation:'chat_leave_review',input:{chat_id:chat.id}})},'Check membership again'):null),
      chat.chatType && chat.chatType!=='group'?h('p',{className:'vwe-small'},'Leaving is available for group chats. You can handle this conversation in Teams.'):null,
      receipt?h(ChatReceipt,{job:receipt,historical:!left}):null);}),
    inventory && ((inventory.input.page || 1)>1 || inventory.data.next_page)?h('nav',{className:'vwe-actions','aria-label':'Chat pages'},
      (inventory.input.page || 1)>1?h(Button,{quiet:true,disabled,onClick:()=>run({kind:'operation',operation:'teams_chats',input:{...inventory.input,page:inventory.input.page-1}})},'Previous chats'):null,
      h('span',{className:'vwe-small',style:{alignSelf:'center'}},'Page '+(inventory.input.page || 1)),
      inventory.data.next_page?h(Button,{quiet:true,disabled,onClick:()=>run({kind:'operation',operation:'teams_chats',input:{...inventory.input,page:inventory.data.next_page}})},'Next chats'):null):null,
    (inventory?.data?._content_notes || []).map((note,i)=>h('p',{className:'vwe-small',key:i},note)),
    !unique.length?h('p',{className:'vwe-small'},'Browse chats or paste a chat link to choose which conversations deserve your attention.'):null);
}
function ChatLeaveReview({data,job,leaves,memberships,onConfirm,disabled}) {
  const chat=data?.chat,approval=data?.approved;
  if(!chat?.id)return h('p',{className:'vwe-small'},'No chat is available to review.');
  const left=chatWasLeft(leaves,chat.id,memberships),eligible=job.operation==='chat_leave_review' && data.can_leave===true && chat.chatType==='group' && approval?.chat_id===chat.id && approval.expected_user_id && approval.expected_membership_id && new Date(approval.expires_at).getTime()>Date.now();
  return h('section',{'aria-label':'Leave chat review',className:'vwe-group'},h('h3',null,'Leave '+chatName(chat)+'?'),
    h('p',{className:'vwe-small'},'This removes you from this group chat in Microsoft Teams. VWE will stop including it in your brief. To return, someone may need to add you again.'),
    safeUrl(chat.webUrl)?h('a',{className:'vwe-link',href:chat.webUrl,target:'_blank',rel:'noopener noreferrer'},'Open this chat in Teams ↗'):null,
    !left && eligible?h('div',{className:'vwe-actions'},h(Button,{primary:true,disabled,onClick:()=>onConfirm(job)},'Confirm leave chat')):!left?h('p',{className:'vwe-small'},data.reason || 'This review cannot authorize leaving the chat. Review it again if it has expired.'):null,
    leaves.filter(value=>value.chat_id===chat.id).map(value=>h(ChatReceipt,{key:value.id,job:value,historical:!left})));
}
function EmailTriage({data,scanId,disabled,review,onReview,onCleanup,onCopy,copiedRule,email}) {
  const coverage=data.coverage || {},threads=data.active_threads || [],suggestions=data.sender_suggestions || [];
  return h('div',null,
    h('p',{className:'vwe-small'},'Interests: the last '+(coverage.interest_days || 15)+' days. Sender history: the last '+(coverage.history_days || 90)+' days. Review again to refresh these rolling windows.'),
    data.generated_at?h('p',{className:'vwe-small'},'Reviewed '+new Date(data.generated_at).toLocaleString()):null,
    h('p',{className:'vwe-small'},[['inbox_checked','inbox'],['recent_checked','recent'],['sent_checked','sent']].filter(([key])=>coverage[key]!=null).map(([key,label])=>coverage[key]+' '+label+' messages checked').join(' · ')),
    Object.keys(data.source_errors || {}).length?h('div',{className:'vwe-warning'},Object.entries(data.source_errors).map(([key,value])=>key+': '+value).join('\n')):null,
    (data._content_notes || []).map((note,i)=>h('p',{key:i,className:'vwe-small'},note)),
    h('section',{className:'vwe-group'},h('h3',null,'Your active conversations'),
      threads.length?threads.map((thread,i)=>h('article',{className:'vwe-item',key:thread.conversation_id || i,style:{borderLeft:'3px solid var(--va)',paddingLeft:13,marginTop:12}},
        h('div',{className:'vwe-item-title'},thread.subject || thread.latest?.subject || 'Email conversation'),
        h('p',null,thread.reason || ''),h('p',{className:'vwe-small'},(thread.message_count || 0)+' checked messages · '+(thread.sent_count || 0)+' sent · '+(thread.received_count || 0)+' received'),
        thread.latest?.bodyPreview?h('p',null,thread.latest.bodyPreview):null,
        safeUrl(thread.latest?.webLink)?h('a',{className:'vwe-link',href:thread.latest.webLink,target:'_blank',rel:'noopener noreferrer'},'Open conversation ↗'):null,
        thread.latest?.id && email?h(EmailActions,{item:{...thread.latest,conversationId:thread.latest.conversationId || thread.conversation_id},email,disabled}):null)):h('p',{className:'vwe-small'},'No active conversations were identified in the checked email.')),
    h('section',{className:'vwe-group'},h('h3',null,'Sender suggestions'),h('p',{className:'vwe-small'},'Use the observed read and unread counts to decide what to keep.'),
      suggestions.length?suggestions.map((suggestion,i)=>{
        const sender=suggestion.sender || '',messages=suggestion.messages || [],expanded=review?.scan_id===scanId && review?.sender===sender;
        const rule=suggestion.rule_proposal || {},from=rule.from_address || sender;
        return h('article',{className:'vwe-item',key:sender || i},h('div',{className:'vwe-item-title'},suggestion.name || sender),suggestion.name?h('p',{className:'vwe-small'},sender):null,
          h('p',null,suggestion.reason || ''),h('p',{className:'vwe-small'},(suggestion.read_count || 0)+' read · '+(suggestion.unread_count || 0)+' unread among '+(suggestion.checked_count || 0)+' checked messages.'),
          h('h3',null,'Suggested Outlook rule'),h('p',null,'From '+from+' → Archive; mark as read.'),h('p',{className:'vwe-small'},'A proposal for future mail. VWE does not create Outlook rules.'),
          h('div',{className:'vwe-actions'},h(Button,{quiet:true,disabled,onClick:()=>onCopy(sender,'From: '+from+'\nMove to: Archive\nMark as read: Yes'),'aria-label':'Copy rule for '+sender},copiedRule===sender?'Copied rule':'Copy rule'),
            messages.length?h(Button,{quiet:true,disabled,'aria-label':'Review cleanup for '+sender,onClick:()=>onReview(expanded?null:{scan_id:scanId,sender})},expanded?'Hide cleanup review':'Review cleanup'):null),
          expanded?h('section',{'aria-label':'Cleanup review for '+sender,style:{border:'1px solid var(--border)',borderRadius:10,padding:14,marginTop:12}},
            h('h3',null,'Review these messages'),h('p',null,'Move these '+messages.length+' messages to Archive and mark them read.'),
            h('ul',{style:{paddingLeft:18}},messages.map((message,index)=>h('li',{key:message.id || index,style:{marginBottom:9,fontSize:12}},safeUrl(message.webLink)?h('a',{className:'vwe-link',href:message.webLink,target:'_blank',rel:'noopener noreferrer'},message.subject || 'Untitled email'):message.subject || 'Untitled email',message.receivedDateTime?h('span',{className:'vwe-small'},' · '+new Date(message.receivedDateTime).toLocaleString()):null))),
            h('p',{className:'vwe-small'},'Only this reviewed set will be changed. A cleanup review expires after 30 minutes.'),
            h(Button,{primary:true,disabled,'aria-label':'Archive and mark read for '+sender,onClick:()=>onCleanup(scanId,sender)},'Archive and mark read')):null);
      }):h('p',{className:'vwe-small'},'No sender cleanup suggestions were found in the checked messages.')));
}
function EmailCleanup({data}) {
  const moved=data.moved_count || 0;
  return h('section',null,h('h3',null,data.sender || 'Reviewed email'),
    h('p',null,moved+(moved===1?' message':' messages')+' moved to Archive. '+(data.read_count || 0)+' marked read.'),
    data.partial?h('div',{className:'vwe-warning'},'Some messages could not be updated. Review the results below.'):null,
    (data.receipts || []).map((receipt,i)=>h('article',{className:'vwe-item',key:receipt.message_id || i},h('div',{className:'vwe-item-title'},'Message '+(i+1)),
      h('p',null,[receipt.moved?'Moved to Archive':'',receipt.marked_read?'Marked read':'',receipt.skipped?'Skipped':''].filter(Boolean).join(' · ')),receipt.error?h('p',{className:'vwe-small'},receipt.error):null)));
}
const meetingTime=value=>value?.dateTime?String(value.dateTime).replace('T',' ').replace(/:00(?:\.0+)?$/,'')+(value.timeZone?' ('+value.timeZone+')':''):'Time unavailable';
const meetingResponseLabel=response=>({accept:'Accept',tentative:'Tentative',decline:'Decline',accepted:'Accepted',tentativelyaccepted:'Tentative',declined:'Declined',notresponded:'Not answered',none:'Not answered',organizer:'Organizer'}[String(response || '').toLowerCase()] || response || 'Not answered');
function MeetingResponseReceipt({job}) {
  if(!job)return null;
  const receipt=job.result?.meeting_response || {},response=job.response || receipt.response;
  const failure=job.error || receipt.error || 'The outcome could not be confirmed.';
  return h('p',{className:'vwe-small',role:'status'},isActive(job)?'Sending your response…':receipt.status==='skipped'?'Skipped: '+(receipt.error || 'This response was not sent.'):job.status==='failed'?'Response not confirmed: '+failure+(/check outlook/i.test(failure)?'':' Check Outlook before retrying.'):job.status==='completed'?'Sent to the organizer: '+meetingResponseLabel(response)+'.':job.status);
}
const meetingResponseLocks=(job,runId,fingerprint)=>['queued','running'].includes(job.status) || job.status==='completed' && (job.run_id===runId || !job.fingerprint || !fingerprint || job.fingerprint===fingerprint) || Boolean(job.requires_review && job.run_id===runId);
const meetingReviewSignature=(data,responses)=>JSON.stringify({future_complete:data?.coverage?.future_complete,limits:data?.limits,meetings:(data?.meetings || []).map(meeting=>({event_id:meeting.event_id,fingerprint:meeting.fingerprint,subject:meeting.subject,start:meeting.start,end:meeting.end,organizer:meeting.organizer,can_respond:meeting.can_respond,is_organizer:meeting.is_organizer,limit_blocked:meeting.limit_blocked,recommendation:meeting.recommendation})),responses:responses.map(job=>({id:job.id,event_id:job.event_id,status:job.status,run_id:job.run_id,requires_review:job.requires_review}))});
function MeetingBatchStatus({job}) {
  if(!job)return null;
  const result=job.result?.meeting_batch || {},total=job.total ?? result.total ?? 0;
  return h('section',{'aria-label':'Meeting batch progress',style:{margin:'12px 0'}},
    h('p',{className:'vwe-small',role:'status'},isActive(job)?'Applying decisions: '+(job.completed_count || 0)+' of '+total+' processed. Continues in the background.':'Meeting decisions: '+(result.sent_count || 0)+' sent · '+(result.failed_count || 0)+' need review · '+(result.skipped_count || 0)+' skipped.'),
    job.error?h('p',{className:'vwe-small'},job.error+' Check Outlook before trying again.'):null,
    (result.receipts || []).map((receipt,i)=>h('p',{key:receipt.event_id || i,className:'vwe-small'},(receipt.subject || 'Invitation '+(i+1))+': '+(receipt.status==='responded'?'Sent '+meetingResponseLabel(receipt.response):receipt.status==='skipped'?'Skipped':'Response not confirmed. Check Outlook.')+(receipt.error?' '+receipt.error:''))));
}
function MeetingsReview({data,runId,responses=[],batches=[],draft={},preview,onEdit,onPreview,onApply,disabled}) {
  const limits=data.limits || {},maxMinutes=limits.max_daily_minutes || 120,maxConcurrent=limits.max_concurrent || 2;
  const blocked=meeting=>meeting.limit_blocked && data.coverage?.future_complete!==true;
  const eligible=meeting=>meeting.can_respond && !meeting.is_organizer && !responses.some(job=>job.event_id===meeting.event_id && meetingResponseLocks(job,runId,meeting.fingerprint));
  const decision=meeting=>{const value=draft[meeting.event_id] || meeting.recommendation || 'skip';return blocked(meeting) && value!=='decline'?'skip':['accept','tentative','decline','skip'].includes(value)?value:'skip';};
  const decisions=(data.meetings || []).filter(eligible).map(meeting=>({event_id:meeting.event_id,response:decision(meeting)})).filter(choice=>choice.response!=='skip');
  const signature=meetingReviewSignature(data,responses),selectedPreview=preview?.run_id===runId && preview?.signature===signature?preview:null;
  return h('div',null,
    h('p',{className:'vwe-small'},'Your limits: '+maxMinutes+' meeting minutes per day and '+maxConcurrent+' at the same time. Meetings you organize keep priority.'),
    h('p',{className:'vwe-small'},'Each choice starts with the recommendation. Change a choice or choose Decide later, then apply the decisions you reviewed.'),
    data.generated_at?h('p',{className:'vwe-small'},'Reviewed '+new Date(data.generated_at).toLocaleString()):null,
    Object.keys(data.source_errors || {}).length?h('div',{className:'vwe-warning'},Object.entries(data.source_errors).map(([key,value])=>key+': '+value).join('\n')):null,
    (data._content_notes || []).map((note,i)=>h('p',{key:i,className:'vwe-small'},note)),
    (data.days || []).length?h('div',{className:'vwe-group'},h('h3',null,'Projected daily load'),h('p',{className:'vwe-small'},'Includes your existing commitments and the suggested responses.'),(data.days || []).map((day,i)=>h('p',{key:day.date || i,className:'vwe-small'},(day.date || day.day || 'Day '+(i+1))+' · '+(day.meeting_minutes ?? day.total_minutes ?? 0)+' minutes'+(day.over_daily_limit?' · Existing load exceeds your limit':'')))):null,
    (data.meetings || []).length?(data.meetings || []).map((meeting,i)=>{
      const eventId=meeting.event_id,own=Boolean(meeting.is_organizer),latest=responses.find(job=>job.event_id===eventId);
      const alreadySent=responses.some(job=>job.event_id===eventId && meetingResponseLocks(job,runId,meeting.fingerprint));
      const locked=disabled || !meeting.can_respond || own || alreadySent;
      const duration=meeting.duration_minutes ?? Math.round((Date.parse(meeting.end?.dateTime)-Date.parse(meeting.start?.dateTime))/60000);
      const organizer=meeting.organizer?.emailAddress || {},response=typeof meeting.response==='string'?meeting.response:meeting.response?.response;
      return h('article',{className:'vwe-item',key:eventId || i,'aria-label':'Meeting '+(meeting.subject || 'Untitled invitation')},
        h('div',{className:'vwe-row',style:{flexWrap:'wrap'}},h('div',{className:'vwe-item-title'},meeting.subject || 'Untitled invitation'),h('span',{className:'vwe-pill'},own?'Your meeting · priority':'Suggested: '+meetingResponseLabel(meeting.recommendation))),
        h('p',null,meetingTime(meeting.start)+' → '+meetingTime(meeting.end)),
        h('p',{className:'vwe-small'},[Number.isFinite(duration) && duration>=0?duration+' minutes':'',organizer.name || organizer.address?'Organizer: '+[organizer.name,organizer.address].filter(Boolean).join(' · '):'',meeting.attendee_count!=null?meeting.attendee_count+' attendees':'',meeting.recurring?'Recurring meeting':''].filter(Boolean).join(' · ')),
        h('p',{className:'vwe-small'},'Current response: '+meetingResponseLabel(response)),
        (meeting.reasons || []).map((reason,index)=>h('p',{key:index,className:'vwe-small'},reason)),
        meeting.bodyPreview?h('p',null,String(meeting.bodyPreview).slice(0,1200)):null,
        own?h('p',{className:'vwe-small'},'You organize this meeting. It is kept as a priority.'):!meeting.can_respond?h('p',{className:'vwe-small'},'Open the original invitation to manage this meeting.'):alreadySent?null:h('label',{className:'vwe-field'},h('span',{className:'vwe-small'},'Your decision'),h('select',{'aria-label':'Your decision for '+(meeting.subject || 'this meeting'),value:decision(meeting),disabled:locked,onChange:event=>onEdit(runId,eventId,event.target.value)},['accept','tentative','decline','skip'].map(choice=>h('option',{key:choice,value:choice,disabled:Boolean(blocked(meeting) && ['accept','tentative'].includes(choice))},choice==='skip'?'Decide later':meetingResponseLabel(choice))))),
        blocked(meeting) && !own?h('p',{className:'vwe-small'},'Accept and Tentative are unavailable for this review. Check the reasons above.'):null,
        latest?.requires_review && latest.run_id===runId?h('p',{className:'vwe-small'},'Review invitations again before choosing another response for this meeting.'):null,
        h(MeetingResponseReceipt,{job:latest}),safeUrl(meeting.webLink)?h('a',{className:'vwe-link',href:meeting.webLink,target:'_blank',rel:'noopener noreferrer'},'Open original invitation ↗'):null);
    }):h('p',{className:'vwe-small'},'No invitations were found in the reviewed period.'),
    h('div',{className:'vwe-actions'},h(Button,{primary:true,disabled:disabled || !decisions.length,onClick:()=>onPreview({run_id:runId,decisions,signature})},'Apply decisions'),h('span',{className:'vwe-small',style:{alignSelf:'center'}},decisions.length+' responses ready')),
    selectedPreview?h('section',{'aria-label':'Meeting decisions review',style:{border:'1px solid var(--border)',borderRadius:10,padding:14,marginTop:14}},h('h3',null,'Review '+selectedPreview.decisions.length+' responses'),
      h('p',{className:'vwe-small'},'These responses will be sent to the meeting organizers. Decide later sends nothing.'),
      h('p',{className:'vwe-small'},'Your edited choices are checked together against your calendar limits before sending.'),
      h('p',{className:'vwe-small'},['accept','tentative','decline'].map(response=>{const count=selectedPreview.decisions.filter(choice=>choice.response===response).length;return count?count+' '+meetingResponseLabel(response):'';}).filter(Boolean).join(' · ')),
      selectedPreview.decisions.map(choice=>{const meeting=(data.meetings || []).find(value=>value.event_id===choice.event_id),organizer=meeting?.organizer?.emailAddress || {};return h('article',{className:'vwe-item',key:choice.event_id},h('div',{className:'vwe-item-title'},(meeting?.subject || 'Untitled invitation')+' · '+meetingResponseLabel(choice.response)),h('p',{className:'vwe-small'},meetingTime(meeting?.start)+' → '+meetingTime(meeting?.end)),h('p',{className:'vwe-small'},'Send to '+(organizer.address || organizer.name || 'the organizer')+'.'));}),
      h('div',{className:'vwe-actions'},h(Button,{primary:true,disabled,onClick:()=>onApply(selectedPreview)},'Send '+selectedPreview.decisions.length+(selectedPreview.decisions.length===1?' response':' responses')),h(Button,{quiet:true,disabled,onClick:()=>onPreview(null)},'Cancel decisions'))):null,
    batches.filter(job=>job.run_id===runId).map(job=>h(MeetingBatchStatus,{key:job.id,job})));
}
function EmailActionReceipt({job}) {
  if(!job)return null;
  const receipt=job.result?.email_action || {},action=job.action || receipt.action;
  const completed={ignore:'Ignored in future VWE briefs.',always_ignore:'Sender ignored in future VWE briefs.',follow:'Following this conversation in VWE.',unfollow:'Conversation no longer followed in VWE.',unignore:'Email restored to future VWE briefs.',unignore_sender:'Sender restored to future VWE briefs.',delete:'Moved to Deleted Items.',tag:'Category added: '+(job.tag || receipt.tag || '')+'.'};
  return h('div',{className:'vwe-small',role:'status'},isActive(job)?'Updating this email…':job.status==='failed'?'Email action failed: '+(job.error || receipt.error || 'Please try again.'):job.status==='completed'?completed[action] || 'Email updated.':job.status);
}
function EmailActions({item,email,disabled}) {
  if(!item?.id || !email?.runId)return null;
  const sender=String(item.from?.emailAddress?.address || '').trim().toLowerCase(),prefs=email.preferences || {};
  const ignored=(prefs.ignored_messages || []).includes(item.id),ignoredSender=(prefs.ignored_senders || []).some(value=>value.toLowerCase()===sender);
  const followed=(prefs.followed_threads || []).some(thread=>thread.conversation_id===(item.conversationId || item.conversation_id) || thread.message_id===item.id);
  const actions=(email.actions || []).filter(job=>job.message_id===item.id),latest=actions[0];
  const categories=[...new Set([...(item.categories || []),...actions.filter(job=>job.status==='completed' && (job.action || job.result?.email_action?.action)==='tag').flatMap(job=>job.result?.email_action?.categories || [job.tag || job.result?.email_action?.tag]).filter(Boolean)])];
  const panel=email.panel?.run_id===email.runId && email.panel?.message_id===item.id?email.panel:null;
  const act=(action,extra={})=>email.onAction(email.runId,item.id,action,extra);
  const choose=kind=>email.onPanel({run_id:email.runId,message_id:item.id,kind,tag:''});
  return h('section',{'aria-label':'Email actions for '+(item.subject || 'this email'),style:{marginTop:12}},
    categories.length?h('p',{className:'vwe-small'},'Categories: '+categories.join(' · ')):null,
    ignored || ignoredSender || followed?h('p',{className:'vwe-small'},[ignored?'Ignored in VWE':'',ignoredSender?'Sender ignored in VWE':'',followed?'Following conversation in VWE':''].filter(Boolean).join(' · ')):null,
    h('div',{className:'vwe-actions'},
      h(Button,{quiet:true,disabled,onClick:()=>act(ignored?'unignore':'ignore')},ignored?'Undo ignore':'Ignore'),
      h(Button,{quiet:true,disabled,onClick:()=>act(ignoredSender?'unignore_sender':'always_ignore')},ignoredSender?'Stop ignoring sender':'Always ignore'),
      h(Button,{quiet:true,disabled,onClick:()=>choose('delete')},'Delete'),
      h(Button,{quiet:true,disabled,onClick:()=>act(followed?'unfollow':'follow')},followed?'Unfollow':'Follow'),
      h(Button,{quiet:true,disabled,onClick:()=>choose('tag')},'Tag')),
    h('p',{className:'vwe-small'},'Ignore and Follow apply to VWE. Delete moves this email to Deleted Items. Tags are Outlook categories.'),
    panel?.kind==='delete'?h('section',{'aria-label':'Delete review',style:{border:'1px solid var(--border)',borderRadius:10,padding:12,marginTop:10}},h('h3',null,'Delete this email'),h('p',null,item.subject || 'Untitled email'),h('p',{className:'vwe-small'},sender || item.from?.emailAddress?.name || 'Sender unavailable'),h('p',{className:'vwe-small'},'Move this email to Deleted Items.'),h('div',{className:'vwe-actions'},h(Button,{disabled,primary:true,onClick:()=>act('delete',{confirm:true})},'Move to Deleted Items'),h(Button,{disabled,quiet:true,onClick:()=>email.onPanel(null)},'Cancel delete'))):null,
    panel?.kind==='tag'?h('section',{style:{marginTop:12}},h(Dictation,{api:email.api,value:panel.tag || '',onChange:tag=>email.onPanel({...panel,tag}),disabled,placeholder:'Speak or type an Outlook category',onError:email.onError}),h('div',{className:'vwe-actions'},h(Button,{disabled:disabled || !panel.tag?.trim(),primary:true,onClick:()=>act('tag',{tag:panel.tag.trim()})},'Apply category'),h(Button,{disabled,quiet:true,onClick:()=>email.onPanel(null)},'Cancel tag'))):null,
    h(EmailActionReceipt,{job:latest}));
}
function EmailChoices({preferences={},actions=[],onRemove,disabled}) {
  const messages=preferences.ignored_messages || [],senders=preferences.ignored_senders || [],threads=preferences.followed_threads || [];
  if(!messages.length && !senders.length && !threads.length)return null;
  return h('section',{className:'vwe-card',style:{marginBottom:18}},h('h3',null,'Saved email choices'),
    senders.map(sender=>h('div',{className:'vwe-item',key:'sender:'+sender},h('div',{className:'vwe-item-title'},sender),h('p',{className:'vwe-small'},'Ignored sender in VWE'),h(Button,{quiet:true,disabled,onClick:()=>onRemove({action:'unignore_sender',sender})},'Restore sender'))),
    threads.map(thread=>h('div',{className:'vwe-item',key:'thread:'+thread.conversation_id},h('div',{className:'vwe-item-title'},thread.subject || thread.sender || 'Followed conversation'),h('p',{className:'vwe-small'},'Following in VWE'),h(Button,{quiet:true,disabled,onClick:()=>onRemove({action:'unfollow',conversation_id:thread.conversation_id})},'Stop following'))),
    messages.map((id,i)=>h('div',{className:'vwe-item',key:'message:'+id},h('div',{className:'vwe-item-title'},actions.find(job=>job.message_id===id && job.subject)?.subject || 'Ignored email '+(i+1)),h(Button,{quiet:true,disabled,onClick:()=>onRemove({action:'unignore',message_id:id})},'Restore email'))));
}
function safeUrl(value) { try { const u = new URL(value); return u.protocol === 'https:' ? value : null; } catch { return null; } }
function Markdown({ text }) {
  if (host.MarkdownRenderer) return h(host.MarkdownRenderer, { content:text, children:text });
  return h('div', null, String(text || '').split(/\n\n+/).map((p, i) => h('p', { key:i, style:{whiteSpace:'pre-wrap'} }, p.split(/(\[[^\]]+\]\(https:\/\/[^)\s]+\))/g).map((s, n) => {
    const m = s.match(/^\[([^\]]+)\]\((https:\/\/[^)\s]+)\)$/);
    return m && safeUrl(m[2]) ? h('a', { key:n, href:m[2], target:'_blank', rel:'noopener noreferrer' }, m[1]) : s.replace(/^#{1,4}\s/gm,'').replace(/\*\*/g,'');
  }))));
}
function Dictation({ api, value, onChange, disabled, placeholder, multiline=false, onError }) {
  const [phase,setPhase] = useState('');
  const recorder = useRef(null), stream = useRef(null), mounted = useRef(true), cutoff = useRef(null);
  useEffect(() => { mounted.current=true; return () => { mounted.current=false; clearTimeout(cutoff.current); if(recorder.current?.state==='recording') recorder.current.stop(); stream.current?.getTracks().forEach(t=>t.stop()); }; }, []);
  const record = async () => {
    if(recorder.current?.state==='recording') { recorder.current.stop(); return; }
    try {
      if(!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder==='undefined') throw new Error('Dictation is unavailable in this browser.');
      stream.current = await navigator.mediaDevices.getUserMedia({audio:true});
      const mime = ['audio/webm;codecs=opus','audio/mp4','audio/ogg'].find(x=>MediaRecorder.isTypeSupported(x));
      const mr = new MediaRecorder(stream.current, mime?{mimeType:mime}:undefined); recorder.current=mr;
      const chunks=[]; mr.ondataavailable=e=>{if(e.data.size) chunks.push(e.data);};
      mr.onstop = async () => {
        clearTimeout(cutoff.current); stream.current?.getTracks().forEach(t=>t.stop()); if(!mounted.current) return;
        setPhase('transcribing');
        try {
          const ext=mr.mimeType.includes('mp4')?'mp4':mr.mimeType.includes('ogg')?'ogg':'webm';
          const fd=new FormData(); fd.append('audio',new Blob(chunks,{type:mr.mimeType}),'recording.'+ext);
          const response=await api.raw('/api/stt/transcribe',{method:'POST',body:fd}); const data=await response.json();
          if(!response.ok || !data.text) throw new Error(data.error || 'No speech was detected.');
          // Insert the transcript as editable text. Wording improvement is a
          // separate, explicit action (Improve wording) so the spoken text is
          // never silently rewritten and stays recoverable.
          const raw=[value.trim(),data.text.trim()].filter(Boolean).join(' '); if(mounted.current) onChange(raw);
        } catch(e) { if(mounted.current) onError(e.message); } finally { if(mounted.current) setPhase(''); }
      };
      mr.start(); setPhase('recording'); cutoff.current=setTimeout(()=>{if(mr.state==='recording') mr.stop();},90000);
    } catch(e) { stream.current?.getTracks().forEach(t=>t.stop()); setPhase(''); onError(e.message); }
  };
  return h('div',{className:'vwe-prompt'},
    h(multiline?'textarea':'input',{rows:multiline?1:undefined,value,placeholder,onChange:e=>onChange(e.target.value),disabled}),
    h('button',{type:'button',className:'vwe-mic'+(phase==='recording'?' live':''),onClick:record,disabled:disabled || Boolean(phase && phase!=='recording'),'aria-label':phase==='recording'?'Stop dictation':'Dictate',title:phase==='recording'?'Stop dictation':'Dictate'},phase && phase!=='recording'?'…':h(Icon,{name:'mic',size:17})),
    phase?h('span',{className:'vwe-small',role:'status'},phase==='recording'?'Listening. Click to stop dictation.':'Transcribing…'):null);
}
// Explicit, visible "Improve wording" action beside a prose field. Reuses the
// supported rewrite backend (tidy). Empty input is never submitted; a failure
// leaves the text unchanged; the result never auto-submits. The original text
// stays recoverable through an Undo shown after an improvement is applied.
function ImproveWording({ value, onChange, disabled, improve, onError, label='Improve wording' }) {
  const [phase,setPhase] = useState('');
  const [previous,setPrevious] = useState(null);
  const mounted = useRef(true);
  useEffect(() => { mounted.current=true; return () => { mounted.current=false; }; }, []);
  const run = async () => {
    const raw=String(value || '').trim();
    if(!raw || phase==='improving') return;
    setPhase('improving');
    try {
      const clean=await improve(raw);
      if(!mounted.current) return;
      if(clean && clean!==raw){ setPrevious(value); onChange(clean); } else setPrevious(null);
    } catch(e) { if(mounted.current) onError?.(e.message); }
    finally { if(mounted.current) setPhase(''); }
  };
  const undo = () => { if(previous==null) return; onChange(previous); setPrevious(null); };
  const empty=!String(value || '').trim();
  return h('div',{className:'vwe-actions'},
    h(Button,{quiet:true,disabled:disabled || empty || phase==='improving',onClick:run,'aria-label':label},
      phase==='improving'?'Improving…':label),
    previous!=null?h(Button,{quiet:true,disabled,onClick:undo,'aria-label':'Undo wording improvement'},'Undo'):null,
    phase==='improving'?h('span',{className:'vwe-small',role:'status',style:{alignSelf:'center'}},'Improving your wording…'):null);
}
function Item({ item, operation, input={}, run, settings, save, disabled=false, teamNames={}, email, depth=0 }) {
  if(!item || typeof item!=='object') return h('p',{className:'vwe-small'},String(item??''));
  if(operation==='email_interest' && item.latest)return h('article',{className:'vwe-item',style:{borderLeft:'3px solid var(--va)',paddingLeft:13}},h('p',{className:'vwe-small'},item.reason || 'An active email conversation'),h(Item,{item:{...item.latest,conversationId:item.latest.conversationId || item.conversation_id},operation:'mail_read',input,run,settings,save,disabled,teamNames,email,depth:depth+1}));
  const title=item.subject || item.displayName || item.topic || item.name || item.title || item.channel?.displayName || item.chat?.topic || 'Source item';
  const person=item.from?.emailAddress?.name || item.from?.user?.displayName || '';
  const when=item.receivedDateTime || item.createdDateTime || item.lastModifiedDateTime || item.start?.dateTime || '';
  const preview=String(item.bodyPreview || item.description || item.body?.content || item.preview || '').replace(/<[^>]*>/g,' ').replace(/\s+/g,' ');
  const url=safeUrl(item.webLink || item.webUrl || item.channel?.webUrl || item.chat?.webUrl || item.onlineMeeting?.joinUrl);
  const contact=[...(item.emailAddresses || []).map(x=>x.address).filter(Boolean),...(item.businessPhones || []),...(item.homePhones || []),item.mobilePhone].filter(Boolean).join(' · ');
  const actions=[]; const call=(label,op,args,context)=>actions.push(h(Button,{key:op,quiet:true,disabled,onClick:()=>run({kind:'operation',operation:op,input:args},context)},label));
  if(operation==='mail_search' && item.id) call('Read email','mail_read',{message_id:item.id});
  if(operation==='calendar_search' && item.id) call('Prepare meeting','meeting_prep',{event_id:item.id,document_query:settings.doc_query || ''});
  if(operation==='teams_chats' && item.id) {
    call('Read conversation','teams_chat_messages',{chat_id:item.id,top:15});
    actions.push(h(CoverageSelect,{key:'coverage',label:'Attention for '+chatName(item),value:chatMode(settings,item.id),disabled,onChange:mode=>save({chat_rule:{chat_id:item.id,name:chatName(item),mode}},chatName(item))}));
  }
  if(operation==='teams_list' && item.id) {
    call('Browse channels','teams_channels',{team_id:item.id,top:30},{teamId:item.id,teamName:title});
    actions.push(h(CoverageSelect,{key:'coverage',label:'Default for '+title,value:teamMode(settings,item.id),disabled,onChange:mode=>save(teamPatch(settings,item.id,title,mode))}));
  }
  if(operation==='teams_channels' && item.id && input.team_id) {
    call('Read channel','teams_channel_messages',{team_id:input.team_id,channel_id:item.id,top:15});
    const rule=settings.channel_rules?.find(value=>value.team_id===input.team_id && value.channel_id===item.id);
    actions.push(h(CoverageSelect,{key:'coverage',label:'Coverage for '+title,value:rule?.mode || 'inherit',inherited:teamMode(settings,input.team_id),disabled,onChange:mode=>save(channelPatch(settings,input.team_id,item.id,title,teamName(settings,input.team_id,teamNames),mode),title)}));
  }
  if(operation==='sharepoint_search' && item.id) { call('Browse pages','sharepoint_pages',{site_id:item.id,top:15}); call('Browse lists','sharepoint_lists',{site_id:item.id,top:15}); }
  if(operation==='sharepoint_lists' && item.id && input.site_id) call('Read list','sharepoint_list_items',{site_id:input.site_id,list_id:item.id,top:15});
  return h('article',{className:'vwe-item'},h('div',{className:'vwe-item-title'},title),
    item._context_only?h('p',{className:'vwe-small'},'Thread context'):null,
    person || when?h('p',{className:'vwe-small'},[person,when?new Date(when).toLocaleString():''].filter(Boolean).join(' · ')):null,
    preview?h('p',null,preview.slice(0,1700)):null,
    contact?h('p',null,contact):null,
    item.error?h('div',{className:'vwe-warning'},item.error):null,
    typeof item.content==='string'?h('p',null,item.content.slice(0,4000)):null,
    item.messages && depth<8?h(DataView,{data:item.messages,operation:'teams_chat_messages',input,run,settings,save,disabled,teamNames,email,depth:depth+1}):null,
    item.replies && depth<8?h(DataView,{data:item.replies,operation:'teams_channel_messages',input,run,settings,save,disabled,teamNames,email,depth:depth+1}):null,
    h('div',{className:'vwe-actions'},url?h('a',{className:'vwe-link vwe-btn quiet',href:url,target:'_blank',rel:'noopener noreferrer'},'Open original ↗'):null,actions),
    ['mail_search','mail_read'].includes(operation) && item.id && email?h(EmailActions,{item,email,disabled}):null);
}
function DataView({ data,operation,input={},run,settings,save,disabled=false,teamNames={},email,depth=0 }) {
  if(depth>9 || data==null) return null;
  const common={operation,input,run,settings,save,disabled,teamNames,email,depth};
  if(Array.isArray(data)) return data.length?h('div',null,data.map((item,i)=>h(Item,{key:item?.id || i,item,...common}))):h('p',{className:'vwe-small'},'This successful read returned no items.');
  if(typeof data!=='object') return h('p',{className:'vwe-small'},String(data).slice(0,5000));
  if(Array.isArray(data.value)) {
    const inventory=['teams_list','teams_channels'].includes(operation),page=Number(input.page) || 1;
    const changePage=next=>run({kind:'operation',operation,input:{...input,page:next}});
    return h('div',null,h(DataView,{data:data.value,...common,depth:depth+1}),
      inventory && (page>1 || data.next_page)?h('nav',{className:'vwe-actions','aria-label':operation==='teams_list'?'Teams pages':'Channel pages'},
        page>1?h(Button,{quiet:true,disabled,onClick:()=>changePage(page-1)},operation==='teams_list'?'Previous teams':'Previous channels'):null,
        h('span',{className:'vwe-small',style:{alignSelf:'center'}},'Page '+page),
        data.next_page?h(Button,{quiet:true,disabled,onClick:()=>changePage(data.next_page)},operation==='teams_list'?'Next teams':'Next channels'):null):null,
      inventory && Array.isArray(data._content_notes)?data._content_notes.map((note,i)=>h('p',{className:'vwe-small',key:i},note)):null);
  }
  const grouped=Object.entries(data).filter(([k,v])=>['email','email_interest','calendar','teams','chats','channels','documents','event'].includes(k) && v!=null);
  if(grouped.length) return h('div',null,
    Object.keys(data.source_errors || {}).length?h('div',{className:'vwe-warning'},Object.entries(data.source_errors).map(([k,v])=>k+': '+v).join('\n')):null,
    grouped.map(([key,value])=>h('section',{className:'vwe-group',key},h('div',{className:'vwe-group-label'},key==='email_interest'?'Active email conversations':key),h(DataView,{data:value,...common,operation:{email:'mail_search',email_interest:'email_interest',calendar:'calendar_search',documents:'onedrive_search'}[key] || operation,depth:depth+1}))));
  return h(Item,{item:data,...common});
}
const EXPLORE=[
  ['mail_search','Email','Search your email, or leave blank for recent mail'],
  ['calendar_search','Calendar','View your upcoming meetings'],
  ['teams_chats','Teams conversations','List your recent conversations'],
  ['teams_list','Teams channels','Browse your teams and channels'],
  ['onedrive_search','OneDrive files','Search a topic or document name'],
  ['sharepoint_search','SharePoint sites','Search a site name or topic'],
  ['contacts_list','Contacts','List your contacts']
];
export default function WorkingEngineer() {
  const api=useAppApi(),info=useAppInfo(),navigate=useNavigate();
  const [overview,setOverview]=useState(null),[selected,setSelected]=useState(null),[tab,setTab]=useState('brief');
  const [text,setText]=useState(''),[query,setQuery]=useState(''),[source,setSource]=useState('mail_search');
  const [error,setError]=useState(''),[submitting,setSubmitting]=useState(false),[copied,setCopied]=useState(false),[saving,setSaving]=useState(false),[teamNames,setTeamNames]=useState({}),[cleanupReview,setCleanupReview]=useState(null),[copiedRule,setCopiedRule]=useState(''),[emailPanel,setEmailPanel]=useState(null),[saveState,setSaveState]=useState({status:'idle'}),[inventory,setInventory]=useState(null),[meetingReview,setMeetingReview]=useState(null),[meetingDrafts,setMeetingDrafts]=useState({}),[chatInventory,setChatInventory]=useState(null),[chatDetail,setChatDetail]=useState(null),[chatReference,setChatReference]=useState('');
  const selectedId=useRef(''),mounted=useRef(true),lifecycle=useRef(0),loadSerial=useRef(0),detailSerial=useRef(0);
  const settingsRevision=useRef(0),savingRef=useRef(false),cleanupPending=useRef(false),emailPending=useRef(false),preferencesRevision=useRef(0);
  const viewSerial=useRef(0),viewIntent=useRef(null);
  const meetingPending=useRef(false),meetingRevision=useRef(0),meetingDecisionVersion=useRef(0),meetingSnapshot=useRef(null);
  const chatPending=useRef(false),chatRevision=useRef(0),chatSnapshot=useRef(null),chatConfirmed=useRef(new Set());
  const settings=overview?.settings || {},jobs=overview?.jobs || [];
  const emailActions=overview?.email_actions || [],emailPreferences=overview?.email_preferences || {};
  const meetingResponses=overview?.meeting_responses || [];
  const meetingBatches=overview?.meeting_batches || [];
  const chatLeaves=overview?.chat_leaves || [];
  const chatMemberships=overview?.chat_memberships || [];
  const activeJob=jobs.find(j=>j.kind!=='rewrite' && isActive(j));
  const latestBrief=jobs.find(j=>j.kind==='brief');
  const briefLabel=activeJob?.kind==='brief'?'Brief in progress':latestBrief?.status==='completed'?'Refresh my brief':'Build my brief';
  const busy=!overview || submitting || saving || jobs.some(isActive) || emailActions.some(isActive) || meetingResponses.some(isActive) || meetingBatches.some(isActive) || chatLeaves.some(isActive) || isActive(selected);
  const rememberChat=job=>{const found=chatsInventory(job);if(found)setChatInventory(found);const detail=job?.operation==='teams_chat' && job.result?.sources?.find(source=>source.operation==='teams_chat' && !source.error)?.data;if(detail?.id)setChatDetail(detail);};
  const load=useCallback(async(restore=false)=>{
    const epoch=lifecycle.current,serial=++loadSerial.current,revision=settingsRevision.current,preferenceVersion=preferencesRevision.current,meetingVersion=meetingRevision.current,chatVersion=chatRevision.current,view=viewSerial.current;
    const current=()=>mounted.current && lifecycle.current===epoch && loadSerial.current===serial;
    const data=await api.get(BASE+'/overview'); if(!current() || view!==viewSerial.current) return;
    setOverview(previous=>({...data,settings:revision===settingsRevision.current && !savingRef.current?data.settings:previous?.settings || data.settings,email_preferences:preferenceVersion===preferencesRevision.current && !emailPending.current?data.email_preferences:previous?.email_preferences || data.email_preferences,email_actions:preferenceVersion===preferencesRevision.current && !emailPending.current?data.email_actions:previous?.email_actions || data.email_actions,meeting_responses:meetingVersion===meetingRevision.current && !meetingPending.current?data.meeting_responses:previous?.meeting_responses || data.meeting_responses,meeting_batches:meetingVersion===meetingRevision.current && !meetingPending.current?data.meeting_batches:previous?.meeting_batches || data.meeting_batches,chat_leaves:chatVersion===chatRevision.current && !chatPending.current?data.chat_leaves:previous?.chat_leaves || data.chat_leaves}));
    const visible=(data.jobs || []).filter(j=>j.kind!=='rewrite');
    const saved=visible.find(j=>j.id===selectedId.current && (!viewIntent.current || jobTab(j)===viewIntent.current));
    const restorable=visible.filter(j=>!['email_action','meeting_response','meeting_batch'].includes(j.kind));
    const job=restore || !saved?(viewIntent.current?savedViewJob(viewIntent.current,restorable):restorable.find(isActive) || restorable[0]):saved;
    if(!job){selectedId.current='';setSelected(null);setCleanupReview(null);setCopiedRule('');setEmailPanel(null);return;}
    if(selectedId.current!==job.id){selectedId.current=job.id;setSelected(job);setCleanupReview(null);setCopiedRule('');setEmailPanel(null);setTab(viewIntent.current || jobTab(job));}
    const id=job.id,detailRequest=++detailSerial.current;
    const detail=await api.get(BASE+'/runs/'+encodeURIComponent(id));
    if(current() && viewSerial.current===view && selectedId.current===id && detailSerial.current===detailRequest){setSelected(detail.job);const found=teamsInventory(detail.job);if(found)setInventory(found);rememberChat(detail.job);}
  },[api]);
  useEffect(()=>{
    mounted.current=true;const epoch=++lifecycle.current;let timer;
    const poll=async()=>{
      try{await load();}catch(e){if(mounted.current && lifecycle.current===epoch)setError(e.message);}
      if(mounted.current && lifecycle.current===epoch)timer=setTimeout(poll,3500);
    };
    poll();
    return()=>{mounted.current=false;lifecycle.current++;clearTimeout(timer);};
  },[load]);
  const save=async(patch,label)=>{
    if(busy || savingRef.current)return;
    setError('');if(patch.sources && !patch.sources.length){setError('Keep at least one source in your brief.');return;}
    const choice=label || patch.team_rule?.name || patch.channel_rule?.name || patch.chat_rule?.name || (patch.sources?'Brief sources':patch.days?'Time window':patch.chat_ids?'Conversation choices':'Your choices');
    const epoch=lifecycle.current;savingRef.current=true;settingsRevision.current++;setSaving(true);
    setSaveState({status:'saving',label:choice,patch});
    const current=()=>mounted.current && lifecycle.current===epoch;
    try{const data=await api.post(BASE+'/settings',patch);if(current()){setOverview(v=>({...v,settings:data.settings}));setSaveState({status:'saved',label:choice});}}
    catch(e){if(current()){const message=humanError(e);setError(choice+': '+message);setSaveState({status:'failed',label:choice,error:message,patch});}}
    finally{settingsRevision.current++;savingRef.current=false;if(current())setSaving(false);}
  };
  const retrySave=()=>{if(saveState.status==='failed')return save(saveState.patch,saveState.label);};
  const run=async(payload,context)=>{
    if(context?.teamId && context?.teamName)setTeamNames(names=>({...names,[context.teamId]:context.teamName}));
    const epoch=lifecycle.current,view=viewSerial.current;setError('');setSubmitting(true);
    const current=()=>mounted.current && lifecycle.current===epoch;
    try{const data=await api.post(BASE+'/runs',payload);if(!current())return;if(viewSerial.current===view){viewIntent.current=null;viewSerial.current++;detailSerial.current++;selectedId.current=data.job.id;setSelected(data.job);setCleanupReview(null);setCopiedRule('');setEmailPanel(null);setTab(jobTab({...data.job,...payload}));}await load();}
    catch(e){if(current()){setError(e.message);if(e.status===409 || /already active/i.test(e.message || ''))await load(true).catch(()=>{});}}
    finally{if(current())setSubmitting(false);}
  };
  const tidy=async raw=>{
    const data=await api.post(BASE+'/runs',{kind:'rewrite',text:raw});
    for(let i=0;i<100 && mounted.current;i++){await new Promise(r=>setTimeout(r,1500));const detail=await api.get(BASE+'/runs/'+data.job.id);if(detail.job.status==='completed'){await load();return detail.job.result?.text || raw;}if(detail.job.status==='failed')return raw;}
    return raw;
  };
  const openJob=async id=>{
    const epoch=lifecycle.current,serial=++detailSerial.current,view=++viewSerial.current;viewIntent.current=null;
    const job=jobs.find(j=>j.id===id) || {id};
    selectedId.current=id;setSelected(job);setCleanupReview(null);setCopiedRule('');setEmailPanel(null);setTab(jobTab(job));setError('');
    try{const d=await api.get(BASE+'/runs/'+encodeURIComponent(id));if(mounted.current && lifecycle.current===epoch && viewSerial.current===view && selectedId.current===id && detailSerial.current===serial){setSelected(d.job);setTab(jobTab(d.job));const found=teamsInventory(d.job);if(found)setInventory(found);rememberChat(d.job);}}
    catch(e){if(mounted.current && lifecycle.current===epoch && selectedId.current===id && detailSerial.current===serial)setError(e.message);}
  };
  const navigateView=async view=>{
    const epoch=lifecycle.current,navigation=++viewSerial.current,serial=++detailSerial.current;
    viewIntent.current=['email','coverage','brief','explore','meetings','chats'].includes(view)?view:null;setTab(view);setCleanupReview(null);setEmailPanel(null);setMeetingReview(null);setCopiedRule('');
    if(!viewIntent.current)return;
    const job=savedViewJob(view,jobs);selectedId.current=job?.id || '';setSelected(job || null);
    if(!job)return;
    const current=()=>mounted.current && lifecycle.current===epoch && viewSerial.current===navigation && selectedId.current===job.id && detailSerial.current===serial;
    try{const data=await api.get(BASE+'/runs/'+encodeURIComponent(job.id));if(current()){setSelected(data.job);const found=teamsInventory(data.job);if(found)setInventory(found);rememberChat(data.job);}}
    catch(e){if(current())setError(humanError(e));}
  };
  const copyRule=async(sender,text)=>{
    const epoch=lifecycle.current,id=selectedId.current;
    try{await navigator.clipboard.writeText(text);if(mounted.current && lifecycle.current===epoch && selectedId.current===id)setCopiedRule(sender);}
    catch{if(mounted.current && lifecycle.current===epoch)setError('Copy is unavailable in this browser.');}
  };
  const cleanup=async(scanId,sender)=>{
    if(busy || cleanupPending.current || emailPending.current || selectedId.current!==scanId || cleanupReview?.scan_id!==scanId || cleanupReview?.sender!==sender)return;
    const epoch=lifecycle.current,view=viewSerial.current;cleanupPending.current=true;setSubmitting(true);setError('');
    const current=()=>mounted.current && lifecycle.current===epoch;
    try{
      const data=await api.post(BASE+'/email/cleanup',{scan_id:scanId,sender,confirm:true});
      if(!current())return;
      if(viewSerial.current===view){viewSerial.current++;viewIntent.current=null;detailSerial.current++;selectedId.current=data.job.id;setSelected(data.job);setCleanupReview(null);setCopiedRule('');setEmailPanel(null);setTab('email');}await load();
    }catch(e){if(current()){setError(e.message);if(e.status===409 || /already active/i.test(e.message || ''))await load(true).catch(()=>{});}}
    finally{cleanupPending.current=false;if(current())setSubmitting(false);}
  };
  const emailAction=async(runId,messageId,action,extra={})=>{
    if(busy || emailPending.current || cleanupPending.current || selectedId.current!==runId)return;
    if(action==='delete' && (extra.confirm!==true || emailPanel?.run_id!==runId || emailPanel?.message_id!==messageId || emailPanel?.kind!=='delete'))return;
    const epoch=lifecycle.current;emailPending.current=true;preferencesRevision.current++;setSubmitting(true);setError('');
    const current=()=>mounted.current && lifecycle.current===epoch;
    try{
      const data=await api.post(BASE+'/email/action',{run_id:runId,message_id:messageId,action,...extra});
      if(!current())return;
      setOverview(value=>({...value,email_actions:[data.job,...(value?.email_actions || []).filter(job=>job.id!==data.job.id)]}));
      if(selectedId.current===runId)setEmailPanel(null);
      preferencesRevision.current++;emailPending.current=false;await load();
    }catch(e){if(current())setError(e.message);}
    finally{preferencesRevision.current++;emailPending.current=false;if(current())setSubmitting(false);}
  };
  const removeEmailPreference=async payload=>{
    if(busy || emailPending.current || cleanupPending.current)return;
    const epoch=lifecycle.current;emailPending.current=true;preferencesRevision.current++;setSubmitting(true);setError('');
    const current=()=>mounted.current && lifecycle.current===epoch;
    try{const data=await api.post(BASE+'/email/preferences',payload);if(current())setOverview(value=>({...value,email_preferences:data.email_preferences}));}
    catch(e){if(current())setError(e.message);}
    finally{preferencesRevision.current++;emailPending.current=false;if(current())setSubmitting(false);}
  };
  const editMeeting=(runId,eventId,response)=>{
    if(busy || selectedId.current!==runId || !['accept','tentative','decline','skip'].includes(response))return;
    meetingDecisionVersion.current++;setMeetingDrafts(drafts=>({...drafts,[runId]:{...(drafts[runId] || {}),[eventId]:response}}));setMeetingReview(null);
  };
  const previewMeetings=proposal=>{
    if(proposal && (busy || selectedId.current!==proposal.run_id || meetingSnapshot.current?.signature!==proposal.signature))return;
    const version=++meetingDecisionVersion.current;setMeetingReview(proposal?{...proposal,view_serial:viewSerial.current,version}:null);
  };
  const applyMeetings=async preview=>{
    const runId=preview?.run_id;
    if(busy || meetingPending.current || emailPending.current || cleanupPending.current || selectedId.current!==runId || !preview?.decisions?.length || preview.version!==meetingDecisionVersion.current || preview.view_serial!==viewSerial.current || meetingSnapshot.current?.run_id!==runId || meetingSnapshot.current?.signature!==preview.signature)return;
    const epoch=lifecycle.current,view=viewSerial.current;meetingPending.current=true;meetingRevision.current++;setSubmitting(true);setError('');
    const current=()=>mounted.current && lifecycle.current===epoch;
    try{
      const data=await api.post(BASE+'/meetings/apply',{run_id:runId,decisions:preview.decisions,confirm:true});
      if(!current())return;
      setOverview(value=>({...value,meeting_batches:[data.job,...(value?.meeting_batches || []).filter(job=>job.id!==data.job.id)]}));
      if(viewSerial.current===view && selectedId.current===runId)setMeetingReview(null);
      meetingRevision.current++;meetingPending.current=false;await load();
    }catch(e){if(current() && viewSerial.current===view && selectedId.current===runId)setError(humanError(e));}
    finally{meetingRevision.current++;meetingPending.current=false;if(current())setSubmitting(false);}
  };
  const resolveChat=()=>{try{const chatId=parseChatReference(chatReference);return run({kind:'operation',operation:'teams_chat',input:{chat_id:chatId}});}catch(e){setError(humanError(e));}};
  const leaveChat=async(review,view)=>{
    const data=chatLeaveData(review),chatId=data?.chat?.id,signature=chatLeaveSignature(review);
    if(busy || savingRef.current || chatPending.current || selectedId.current!==review?.id || viewSerial.current!==view || chatSnapshot.current?.signature!==signature || chatConfirmed.current.has(review.id) || chatWasLeft(chatSnapshot.current.leaves,chatId,chatSnapshot.current.memberships) || data?.can_leave!==true || data.chat.chatType!=='group' || data.approved?.chat_id!==chatId || !data.approved.expected_user_id || !data.approved.expected_membership_id || !(new Date(data.approved.expires_at).getTime()>Date.now()))return;
    const epoch=lifecycle.current;chatPending.current=true;chatConfirmed.current.add(review.id);chatRevision.current++;setSubmitting(true);setError('');
    const current=()=>mounted.current && lifecycle.current===epoch;
    try{
      const response=await api.post(BASE+'/chats/leave',{run_id:review.id,chat_id:chatId,confirm:true});
      if(!current())return;
      setOverview(value=>({...value,chat_leaves:[response.job,...(value?.chat_leaves || []).filter(job=>job.id!==response.job.id)]}));
      if(viewSerial.current===view && selectedId.current===review.id){viewSerial.current++;viewIntent.current=null;detailSerial.current++;selectedId.current=response.job.id;setSelected(response.job);setTab('chats');}
      chatRevision.current++;chatPending.current=false;await load();
    }catch(e){if(current() && viewSerial.current===view && selectedId.current===review.id)setError(humanError(e)+' Review the chat again before retrying.');}
    finally{chatRevision.current++;chatPending.current=false;if(current())setSubmitting(false);}
  };
  const explore=()=>{
    const input={top:source==='teams_list'?30:15};
    if(source==='mail_search' || source.includes('search'))input.query=query.trim();
    if(source==='sharepoint_search')input.kind='sites';
    if(source==='calendar_search'){delete input.query;const now=new Date();input.start=now.toISOString();input.end=new Date(now.getTime()+7*86400000).toISOString();}
    run({kind:'operation',operation:source,input});
  };
  const result=selected?.result || {},sources=Array.isArray(result.sources)?result.sources:[];
  const triageData=sources.find(source=>source.operation==='email_triage' && !source.error)?.data;
  const meetingsData=sources.find(source=>source.operation==='meeting_triage' && !source.error)?.data;
  chatSnapshot.current={signature:chatLeaveSignature(selected),leaves:chatLeaves,memberships:chatMemberships};
  meetingSnapshot.current={run_id:selected?.id,signature:meetingReviewSignature(meetingsData,meetingResponses)};
  const email={runId:selected?.id,preferences:emailPreferences,actions:emailActions,panel:emailPanel,onPanel:setEmailPanel,onAction:emailAction,api,onError:setError};
  const answer=result.answer || result.text || selected?.answer || '',selectedView=viewSerial.current;
  const showSummary=tab!=='history' && (selected?jobTab(selected)===tab:tab==='brief') && !(tab==='coverage' && selected?.operation==='teams_list' && inventory?.job_id===selected.id) && !(tab==='chats' && selected?.status==='completed' && (selected.operation==='teams_chats' && chatInventory?.job_id===selected.id || selected.operation==='teams_chat' && sources.some(source=>source.operation==='teams_chat' && !source.error && source.data?.id===chatDetail?.id)));
  const summary=h('section',{className:'vwe-card'},
    h('div',{className:'vwe-row',style:{marginBottom:15}},h('h2',null,selected?.kind==='chat_leave'?'Chat leave result':selected?.operation==='chat_leave_review'?'Review leaving a chat':selected?.kind==='meeting_batch'?'Meeting decisions':selected?.kind==='meeting_response'?'Meeting response':selected?.operation==='meeting_triage'?'Your invitations':selected?.kind==='email_action'?'Email action':selected?.kind==='email_cleanup'?'Email cleanup':selected?.operation==='email_triage'?'Your email review':selected?.kind==='request'?'Your answer':tab==='explore' || selected?.kind==='operation'?'Source results':'Your work brief'),
      answer?h('button',{className:'vwe-copy',onClick:async()=>{try{await navigator.clipboard.writeText(answer);setCopied(true);setTimeout(()=>setCopied(false),1500);}catch{setError('Copy is unavailable in this browser.');}}},copied?'Copied':'Copy'):null),
    selected?.created_at?h('p',{className:'vwe-small'},(selected.status==='completed'?'Completed ':isActive(selected)?'Started ':'Updated ')+new Date(isActive(selected)?selected.created_at:selected.updated_at || selected.created_at).toLocaleString()):null,
    isActive(selected)?h('div',{className:'vwe-status',role:'status'},h('span',{className:'vwe-dot'}),(selected.phase || 'Starting').replace(/_/g,' ')+'… Continues in the background. You can leave and return.'):null,
    selected && !selected.result && !answer && !isActive(selected)?h('p',{className:'vwe-small'},'Loading your saved result…'):null,
    selected?.error?h('div',{className:'vwe-warning',role:'alert'},selected.error):null,
    (selected?.partial || result.partial) && !result.email_cleanup && !result.meeting_batch?h('div',{className:'vwe-warning'},'Some sources were unavailable. Available results are preserved below.'):null,
    Array.isArray(result.content_notes)?result.content_notes.map((note,i)=>h('p',{key:'content-note-'+i,className:'vwe-small'},note)):null,
    answer?h('div',{className:'vwe-answer'},h(Markdown,{text:answer})):null,
    result.email_cleanup?h(EmailCleanup,{data:result.email_cleanup}):null,
    result.email_action?h(EmailActionReceipt,{job:selected}):null,
    result.meeting_response?h(MeetingResponseReceipt,{job:selected}):null,
    selected?.kind==='meeting_batch'?h(MeetingBatchStatus,{job:selected}):null,
    selected?.kind==='chat_leave'?h(ChatReceipt,{job:selected}):null,
    !selected && overview?h('div',{className:'vwe-empty'},h(Icon,{size:40}),h('h2',null,'A clearer view of your work'),h('p',null,'Gather your mail, meetings and conversations into one short brief. Every answer keeps its source links.'),h(Button,{primary:true,disabled:busy,onClick:()=>run({kind:'brief'})},briefLabel,h(Icon,{name:'arrow',size:16}))):null,
    selected && !isActive(selected) && sources.length?h('div',{style:{marginTop:18}},
      h('div',{className:'vwe-row'},h('span',{className:'vwe-small'},selected.source_count!=null?selected.source_count+' source item(s)':'Retrieved sources'),!answer && selected.status==='completed' && !['meeting_triage','chat_leave_review'].includes(selected.operation)?h(Button,{quiet:true,disabled:busy,onClick:()=>run({kind:'summarize',job_id:selected.id,text:'Summarize these results and include source links.'})},'Summarize results'):null),
      sources.map((s,i)=>h('details',{key:i,open:tab==='explore' || tab==='coverage' || tab==='chats' || tab==='email' || tab==='meetings' || !answer,style:{marginTop:12}},h('summary',{className:'vwe-small',style:{cursor:'pointer',padding:'9px 0'}},(s.operation || 'Sources').replace(/_/g,' ')),s.error?h('div',{className:'vwe-warning'},s.error):s.operation==='chat_leave_review'?h(ChatLeaveReview,{data:s.data,job:selected,leaves:chatLeaves,memberships:chatMemberships,onConfirm:review=>leaveChat(review,selectedView),disabled:busy || selected.status!=='completed' || chatConfirmed.current.has(selected.id)}):s.operation==='meeting_triage'?h(MeetingsReview,{data:s.data || {},runId:selected.id,responses:meetingResponses,batches:meetingBatches,draft:meetingDrafts[selected.id] || {},preview:meetingReview?.view_serial===viewSerial.current?meetingReview:null,onEdit:editMeeting,onPreview:previewMeetings,onApply:applyMeetings,disabled:busy || selected.status!=='completed' || selected.operation!=='meeting_triage'}):s.operation==='email_triage'?h(EmailTriage,{data:s.data || {},scanId:selected.id,disabled:busy || selected.status!=='completed' || selected.kind!=='operation' || selected.operation!=='email_triage',review:cleanupReview,onReview:setCleanupReview,onCleanup:cleanup,onCopy:copyRule,copiedRule,email}):h(DataView,{data:s.data,operation:s.operation,input:s.input || {},run,settings,save,disabled:busy || selected.status!=='completed',teamNames,email})))):null);
  const sidebar=h('aside',{className:'vwe-side'},
    h('section',{className:'vwe-card'},h('h3',null,'Your brief sources'),h('p',{className:'vwe-small'},'Choose what to include. Changes save automatically.'),
      [['email','Email','mail','Unread and recent mail'],['calendar','Calendar','calendar','Upcoming meetings'],['teams','Teams','teams','Selected conversations']].map(([id,label,icon,help])=>h('label',{key:id,className:'vwe-source'},h('span',{className:'vwe-icon'},h(Icon,{name:icon,size:16})),h('div',null,h('h3',null,label),h('p',{className:'vwe-small'},help)),h('input',{type:'checkbox',checked:(settings.sources || ['email','calendar','teams']).includes(id),disabled:busy,onChange:e=>save({sources:e.target.checked?[...new Set([...(settings.sources || ['email','calendar','teams']),id])]:(settings.sources || ['email','calendar','teams']).filter(x=>x!==id)})}))),
      h('div',{className:'vwe-divider'}),h('div',{className:'vwe-field'},h('label',{htmlFor:'vwe-days'},'Time window'),h('select',{id:'vwe-days',value:settings.days || 1,disabled:busy,onChange:e=>save({days:Number(e.target.value)})},[1,3,7,14].map(n=>h('option',{key:n,value:n},n+(n===1?' day':' days'))))),
      h('p',{className:'vwe-small'},'Manage channel attention in Teams coverage and chat attention in Chats. Changes apply to your next brief.'),
      h(Button,{quiet:true,disabled:!overview,onClick:()=>{setSource('teams_list');return navigateView('coverage');}},'Manage Teams coverage'),h(Button,{quiet:true,disabled:!overview,onClick:()=>navigateView('chats')},'Manage chats'),h(Button,{quiet:true,disabled:!overview,onClick:()=>navigateView('email')},'Manage email'),!['coverage','chats'].includes(tab)?h(SettingsSaveStatus,{state:saveState,onRetry:retrySave,disabled:busy}):null,h('span',{className:'vwe-pill'},'On demand')),
    h('section',{className:'vwe-card'},h('h3',null,'Connected through VWE'),h('p',{className:'vwe-small',style:{marginBottom:0}},'Uses your existing Microsoft sign-in. Access is checked when a source is read. Any denied source appears in the result.')),
    h('section',{className:'vwe-card'},h('h3',null,'Keep it simple'),h('p',{className:'vwe-small',style:{marginBottom:0}},'Start with one brief and one useful follow-up.')));
  return h('div',{className:'vwe'},h('style',null,CSS),
    h('header',{className:'vwe-header'},h('div',{className:'vwe-brand'},h('div',{className:'vwe-symbol'},h(Icon,{size:24})),h('div',null,h('h1',null,'Virtual Working Engineer'),h('div',{className:'vwe-small',style:{marginTop:5}},'Your personal view across Microsoft 365'))),h('div',{className:'vwe-row'},h('span',{className:'vwe-pill'},'Proof of concept'),h('button',{className:'vwe-copy',onClick:()=>navigate('/apps/detail/virtual-working-engineer')},'v'+(info.version || '0.1.0')))),
    h('section',{className:'vwe-hero'},h('div',{className:'vwe-kicker'},'One place to catch up'),h('h2',null,'What needs your attention?'),h('p',null,'Speak a request, get a brief, or find the conversation and document you need. Your sources stay one click away.'),
      h(Dictation,{api,value:text,onChange:setText,disabled:busy,multiline:true,placeholder:'For example: What do I need to prepare for this week?',onError:setError}),
      h(ImproveWording,{value:text,onChange:setText,disabled:busy,improve:tidy,onError:setError}),
      h('div',{className:'vwe-shortcuts'},h(Button,{primary:true,disabled:busy || !text.trim(),onClick:()=>run({kind:'request',text:text.trim()})},'Ask my assistant',h(Icon,{name:'arrow',size:15})),h(Button,{disabled:busy,onClick:()=>run({kind:'brief'})},h(Icon,{size:15}),briefLabel),h(Button,{disabled:busy,onClick:()=>{navigateView('explore');setSource('onedrive_search');}},h(Icon,{name:'files',size:15}),'Find a document'))),
    error?h('div',{className:'vwe-warning',role:'alert'},error):null,
    activeJob && (tab==='history' || tab==='coverage' || tab==='email' && jobTab(activeJob)!=='email' || tab==='meetings' && jobTab(activeJob)!=='meetings' || selected?.id!==activeJob.id)?h('div',{className:'vwe-status',role:'status'},h('span',{className:'vwe-dot'}),'Your work continues in the background.',h(Button,{quiet:true,onClick:()=>openJob(activeJob.id)},'View progress')):null,
    h('nav',{className:'vwe-tabs','aria-label':'Working Engineer views',style:{overflowX:'auto'}},[['brief','My brief'],['coverage','Teams coverage'],['chats','Chats'],['email','Email triage'],['meetings','Meetings'],['explore','Explore'],['history','History']].map(([id,label])=>h('button',{key:id,className:'vwe-tab'+(tab===id?' active':''),style:{whiteSpace:'nowrap'},'aria-current':tab===id?'page':undefined,onClick:()=>navigateView(id)},label))),
    !overview && !error?h('div',{className:'vwe-card'},'Loading your workspace…'):h('div',{className:'vwe-layout'},h('main',null,
      tab==='explore'?h('div',{style:{marginBottom:18}},h('div',{className:'vwe-explore'},h('select',{value:source,disabled:busy,'aria-label':'Source to explore',onChange:e=>{setSource(e.target.value);setQuery('');}},EXPLORE.map(([id,label])=>h('option',{key:id,value:id},label))),h(Button,{primary:true,disabled:busy,onClick:explore},h(Icon,{name:'search',size:15}),'Read sources')),
        ['mail_search','onedrive_search','sharepoint_search'].includes(source)?h('div',null,h(Dictation,{api,value:query,onChange:setQuery,disabled:busy,placeholder:EXPLORE.find(x=>x[0]===source)?.[2],onError:setError}),h(ImproveWording,{value:query,onChange:setQuery,disabled:busy,improve:tidy,onError:setError})):h('p',{className:'vwe-small'},EXPLORE.find(x=>x[0]===source)?.[2])):null,
      tab==='coverage'?h(TeamsCoverage,{settings,save,run,disabled:busy,teamNames,saveState,retrySave,inventory}):null,
      tab==='chats'?h(ChatsCoverage,{settings,save,run,disabled:busy,saveState,retrySave,inventory:chatInventory,detail:chatDetail,leaves:chatLeaves,memberships:chatMemberships,api,onError:setError,reference:chatReference,onReference:setChatReference,onResolve:resolveChat}):null,
      tab==='email'?h('section',{className:'vwe-card',style:{marginBottom:18}},h('div',{className:'vwe-row',style:{flexWrap:'wrap'}},h('h2',null,'Email triage'),h(Button,{primary:true,disabled:busy,onClick:()=>run({kind:'operation',operation:'email_triage',input:{}})},h(Icon,{name:'mail',size:15}),'Review my email')),
        triageData?h('p',{className:'vwe-small',role:'status'},(triageData.active_threads || []).length+' active conversations · '+(triageData.sender_suggestions || []).length+' sender suggestions'):!selected?h('p',{className:'vwe-small'},'No saved email review yet. Review my email starts a scan of your messages.'):null,
        h('p',{className:'vwe-small'},'Review active conversations and sender suggestions. A fresh scan refreshes your rolling interests. Review exact messages before approving a cleanup.')):null,
      tab==='email'?h(EmailChoices,{preferences:emailPreferences,actions:emailActions,onRemove:removeEmailPreference,disabled:busy}):null,
      tab==='meetings'?h('section',{className:'vwe-card',style:{marginBottom:18}},h('div',{className:'vwe-row',style:{flexWrap:'wrap'}},h('h2',null,'Meetings'),h(Button,{primary:true,disabled:busy,onClick:()=>run({kind:'operation',operation:'meeting_triage',input:{}})},h(Icon,{name:'calendar',size:15}),'Review invitations')),
        meetingsData?h('p',{className:'vwe-small',role:'status'},(meetingsData.meetings || []).length+' invitations reviewed'):!selected?h('p',{className:'vwe-small'},'Review invitations checks your upcoming meetings and suggests a response.'):null,
        h('p',{className:'vwe-small'},'Keep invitations separate from email. Responses go to the organizer only after your confirmation.')):null,
      tab==='history'?h('section',{className:'vwe-card'},h('h2',null,'Your recent work'),jobs.filter(j=>j.kind!=='rewrite').length?jobs.filter(j=>j.kind!=='rewrite').map(j=>h('button',{key:j.id,className:'vwe-history',onClick:()=>openJob(j.id)},h('div',{className:'vwe-row'},h('span',{style:{fontSize:13,fontWeight:600}},j.text || j.operation?.replace(/_/g,' ') || (j.kind==='brief'?'Personal work brief':j.kind==='meeting_batch'?'Apply meeting decisions':j.kind)),h('span',{className:'vwe-pill'},j.status)),h('div',{className:'vwe-small',style:{marginTop:6}},new Date(j.created_at).toLocaleString()))):h('p',{className:'vwe-small'},'Your completed briefs and searches will appear here.')):showSummary?summary:null),sidebar),
    h('footer',{className:'vwe-foot'},'v'+(info.version || '?')+' proof of concept · Local results · No automatic schedule'));
}
