// Retrieval vocabulary describes requested capabilities, never a chosen package.
const createVerbs='сдела\\p{L}*|созда\\p{L}*|разработ\\p{L}*|собра\\p{L}*|написа\\p{L}*|напиши|закод\\p{L}*|реализ\\p{L}*|build|create|implement|develop|code';
const create=new RegExp(`(?:${createVerbs})(?![\\p{L}\\p{N}_-])`,'iu');
const negatedCreate=new RegExp(`(?:не\\s+|do\\s+not\\s+|don['’]t\\s+|never\\s+)(?:${createVerbs}|дела\\p{L}*|разрабатыва\\p{L}*)(?!\\p{L})`,'iu');
const auxiliaryOutput=new RegExp(`(?:${createVerbs})\\s+(?:\\p{L}+\\s+)?(?:тест\\p{L}*|бэкап\\p{L}*|резервн\\p{L}*|backup|tests?)(?!\\p{L})`,'iu');
const web=/(?:сайт\p{L}*|страниц\p{L}*|веб[ -]?\p{L}*|браузер\p{L}*|интерфейс\p{L}*|фронтенд\p{L}*|website|web\s+app|browser|front[ -]?end)/iu;
const backend=/(?<![\p{L}\p{N}_-])(?:б[эе]кенд\p{L}*|серверн\p{L}*\s+(?:част\p{L}*|логик\p{L}*)|фул[ -]?ст[еэ]к\p{L}*|back[ -]?end|server[ -]?side|full[ -]?stack|\bAPI\b)(?![\p{L}\p{N}_-])/iu;
const marker='\nПоследнее уточнение (при противоречии считать актуальным): ';
const frontendOnly=/(?:только\s+(?:фронтенд\p{L}*|интерфейс\p{L}*)|(?:only|just)\s+(?:the\s+)?front[ -]?end)/iu;

export function implementationQuery(query) {
 const latest=query.split(marker).at(-1);
 const onlyFrontend=frontendOnly.test(latest) && !/(?:не\s+только|not\s+only)\s+(?:фронтенд\p{L}*|интерфейс\p{L}*|front[ -]?end)/iu.test(latest);
 const scope=onlyFrontend ? latest : query;
 if (!create.test(query) || (!web.test(scope) && !backend.test(scope))) return null;
 const intent=query.includes(marker) && create.test(latest) ? latest : query;
 if (negatedCreate.test(intent)) return null;
 if (auxiliaryOutput.test(intent)) return null;
 // Retrieval vocabulary remains broad. Only implementationOperation can bind a
 // visible claim to source evidence for the requested operation.
 if (backend.test(scope) && !onlyFrontend) return 'создать backend API fullstack приложение требования архитектура реализация тестирование feature development pipeline requirements implementation testing';
 return 'создать функциональный веб интерфейс сайт страница frontend design functional interactive web applications components';
}

// Eligibility is a positive grammar over the complete governing predicate. A
// matching verb embedded in another request or a negation gives no authority.
const englishVerb='(?:build|implement|create|develop|code)';
const russianCommand='(?:сделай(?:те)?|создай(?:те)?|разработай(?:те)?|собери(?:те)?|напиши(?:те)?|реализуй(?:те)?)';
const russianInfinitive='(?:сделать|создать|разработать|собрать|написать|реализовать)';
const directVerb=`(?:(?:(?:i|we) (?:want|need) to )?${englishVerb}|${russianCommand}|(?:(?:я|мы) )?(?:хочу|хотим|нужно|надо) ${russianInfinitive})`;
const objectModifiers='(?:(?:a|an|the|our|new|custom|own|новый|новую|и) )*';
const directPrefix=new RegExp(`^(?:(?:please|also|также|пожалуйста) )?${directVerb} ${objectModifiers}$`,'iu');
const additionPrefix=new RegExp(`^(?:(?:i|we) (?:need|want)|(?:(?:а если )?(?:мне |нам )?)нуж(?:ен|н[аоы])) ${objectModifiers}$`,'iu');
const product=/(?<![\p{L}\p{N}_-])(?:web application|web app|website|сайт|приложение|backend|бэкенд|API)(?![\p{L}\p{N}_-])/iu;
const indirect=/(?:план\p{L}*|архитектур\p{L}*|\b(?:plan|review|assessment)\b)/iu;
const turnBoundary=/\n(?:Предыдущее уточнение \d+|Последнее уточнение \(при противоречии считать актуальным\)): /u;
const clauses=/\s*[,;:]\s*|\s+(?:and|и|а также)\s+(?!(?:б[эе]кенд|backend|API)(?!\p{L}))|(?<=[.!?])\s+/iu;
const focusModifier=/^(?:(?:а\s+)?не\s+только|not\s+(?:only|just))\s+(?:the\s+)?(?:фронтенд\p{L}*|front[ -]?end)[.?!]*$/iu;
const governedObject=new RegExp(`(?:${createVerbs}|want|need|нуж(?:ен|н[аоы])|хочу) ${objectModifiers}$`,'iu');
const cancellationPrefix=/(?<![\p{L}\p{N}_-])(?:отмен\p{L}*|исключ\p{L}*|без|не\s+(?:надо|нуж\p{L}*|писать|пиши)|cancel|skip|without|drop|(?:no longer|do not|don['’]t) need)\s+(?:(?:the|a|our|work on|разработк\p{L}*)\s+)*$/iu;
const replacement=/^(?:instead(?:[,.]|\s|$)|вместо\s+этого(?:[,.]|\s|$))/iu;
const referent=/^(?:отмен\p{L}*|пропус\p{L}*|skip|cancel|no longer need|do not need|don't need)\s+(?:это|его|that|it|this)(?:\s|[.!?]|$)/iu;
const exclusive=/^(?:(?:теперь|пока|now)\s+)?(?:только|лишь|only|just)\s/iu;

function affirmativeProject(turn) {
 const first=turn.trim().split(clauses)[0];
 const head=product.exec(first);
 if(!head || first.includes('?') || !directPrefix.test(first.slice(0,head.index)))return false;
 const tail=first.slice(head.index+head[0].length).trim();
 // A completed project predicate, optionally with a simple nominal purpose,
 // can supply the omitted verb of an explicit later addition.
 return /^(?:[.!]?|целиком[.!]?|(?:for|для) (?:[\p{L}-]+ ){0,3}[\p{L}-]+[.!]?)$/iu.test(tail) &&
  !/(?:^| )(?:if|unless|whether|если|когда|ли)(?: |[.!?]|$)/iu.test(tail);
}

function primaryOperation(part,inherited) {
 const head=backend.exec(part);
 if(!head || part.includes('?'))return null;
 const prefix=part.slice(0,head.index);
 if(!directPrefix.test(prefix) && !(additionPrefix.test(prefix) && inherited))return null;

 const after=part.slice(head.index+head[0].length);
 const component=after.match(/^\s+(?:API|app(?:lication)?|service|component|logic|code)(?![\p{L}\p{N}_-])/iu)?.[0]??'';
 const end=head.index+head[0].length+component.length;
 const tail=part.slice(end).trim();
 const complete=/^(?:(?:too|as well)\s*)?[.!?]*$/iu.test(tail);
 // The certificate describes creating code only. Prepositional qualifications
 // and domain genitives remain model-owned irrespective of the length of x.
 const qualification=/^(?:(?:for|для|with|using|via|through|через|используя|с помощью|that|which|котор(?:ый|ая|ое))\s+|[а-яё]+(?:ания|ения)[.!?]?$)/iu;
 if(!complete && !qualification.test(tail))return null;
 const scope=complete?part:part.slice(0,end);
 return {target:head[0],scope,...(complete?{}:{qualifier:tail})};
}

function supersedesImplementation(text,refersToOperation=true) {
 return text.trim().split(clauses).some(part=>{
  const clause=part.trim();
  if(focusModifier.test(clause))return false;
  const match=backend.exec(clause);
  if((refersToOperation && (referent.test(clause) || replacement.test(clause))) || (exclusive.test(clause) && (!match || indirect.test(clause))))return true;
  if(!match)return false;
  const prefix=clause.slice(0,match.index);
  // A new discussion of creating the same object with an unrecognized
  // predicate (e.g. evaluation or retraction) cannot authorize the old repair.
  return cancellationPrefix.test(prefix) || (governedObject.test(prefix) && !primaryOperation(clause,true));
 });
}

export function implementationOperation(query,text) {
 const turns=query.split(turnBoundary);
 const owner=turns.findLastIndex(turn=>turn.includes(text));
 if(owner<0)return null;
 const start=turns[owner].lastIndexOf(text);
 // compactRequirements may have removed a colon or a conjunction. Require
 // the operation to start an actual sentence or a direct revision of intent.
 const preceding=turns[owner].slice(0,start).split(/[.!?;]\s*/u).at(-1).trim();
 if(preceding && !/^передумал[аи]?\s*:$/iu.test(preceding))return null;
 const suffix=turns[owner].slice(start+text.length);
 if(text.length===160 && suffix && !/^[.;!?\n]/u.test(suffix))return null;
 if(supersedesImplementation(suffix) || turns.slice(owner+1).some((turn,index)=>supersedesImplementation(turn,index===0)))return null;
 const [part,...others]=text.split(clauses).map(part=>part.trim()).filter(Boolean);
 if(!part)return null;
 const previous=turns.slice(0,owner);
 const projectAt=previous.findLastIndex(affirmativeProject);
 const inherited=others.some(affirmativeProject) || (projectAt>=0 && !previous.slice(projectAt+1).some(turn=>supersedesImplementation(turn)));
 const operation=primaryOperation(part,inherited);
 if(!operation)return null;
 return {...operation,remainder:[...(operation.qualifier?[operation.qualifier]:[]),...others.filter(part=>!focusModifier.test(part))]};
}

export function implementationScope(query,text) {
 return implementationOperation(query,text)?.target??null;
}
