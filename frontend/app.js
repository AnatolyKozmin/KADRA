const {createApp} = Vue;
const tasteMoments = import('/assets/taste/moments/moments.js');
createApp({
 data(){return {severityLabels:{high:'Высокая важность',medium:'Средняя важность',low:'Низкая важность'},faq:[
 {"question": "Какие документы проверяете?", "answer": "Сейчас можно проверить трудовой договор. Другие виды кадровых документов — в планах.", "onHome": true},
 {"question": "Подойдёт ли фото или скан?", "answer": "Да. Загрузите читаемое фото в JPEG или PNG либо скан в PDF, до 20 МБ на файл. После распознавания вы сможете сверить и исправить текст перед проверкой.", "onHome": true},
 {"question": "Учитываете ли локальные акты компании?", "answer": "Сейчас проверка учитывает ответы из анкеты компании, например режим работы. Загрузка и анализ самих локальных актов пока недоступны.", "onHome": true},
 {"question": "Заменяет ли сервис юриста?", "answer": "КАДРА проверяет условия договора по опубликованным правилам. Для оценки спорного условия или индивидуальной ситуации обратитесь к юристу.", "onHome": true},
 {"question": "Где хранятся данные?", "answer": "Загруженные файлы и результаты хранятся на сервере пилота. Используйте только учебные документы с вымышленными данными.", "onHome": true},
 {question:'В каких форматах можно загрузить договор?',answer:'Поддерживаются PDF, DOCX, JPEG и PNG. Размер одного файла — до 20 МБ. Можно выбрать несколько файлов, каждый станет отдельной проверкой.'},
 {question:'Как проходит проверка?',answer:'Заполните анкету компании и подтвердите согласие до загрузки. После распознавания сверьте текст и поля. Подтвердите данные, чтобы запустить проверку и получить отчёт.'},
 {question:'Что делать, если данные распознаны неверно?',answer:'На экране сверки можно изменить текст договора и найденные поля. Если значение определить не удалось, отметьте это рядом с полем. Проверки, для которых данных недостаточно, попадут в число требующих уточнения.'},
 {question:'Что будет в отчёте?',answer:'В отчёте показаны замечания по важности, фрагменты документа, ссылки на источники, последствия и способы исправления. Также видны пройденные, неприменимые и требующие уточнения проверки. Результат можно скачать в PDF.'},
 {question:'Что означает отсутствие замечаний?',answer:'Результат относится к опубликованным правилам и подтверждённым данным. Если правила ещё не опубликованы, сервис сообщит, что документ не оценён. При чтении результата учитывайте число проверок, требующих уточнения.'},
 {question:'Кто проверяет правовую базу?',answer:'Юрист создаёт карточку правила и передаёт её на рецензию. Опубликовать карточку может другой юрист. Создатель карточки не может одобрить её самостоятельно.'},
 {question:'Как удалить загруженный документ?',answer:'В кабинете рядом с документом есть кнопка «Удалить». Она удаляет запись с исходным файлом, извлечёнными данными и отчётом из рабочей базы. Восстановление через интерфейс не предусмотрено.'},
 {question:'Можно ли загружать реальные договоры?',answer:'Текущая версия предназначена для локальной проверки на учебных данных. Перед использованием реальных договоров нужно настроить окружение и утвердить тексты согласия и политики обработки данных.'}
 ],busy:false,uploading:false,demoTab:'fragment',ruleLabels:{code:'Код правила',title:'Название',severity:'Важность — high, medium или low',condition:'Условия применимости · JSON',assertion:'Проверяемое условие · JSON',article:'Статья или норма',source:'Ссылка на источник',excerpt:'Отрывок нормы',consequence:'Последствие',remedy:'Как исправить'},screen:'home',me:null,email:'',password:'',registering:false,error:'',docs:[],active:null,uncertain:[],consent:false,saved:false,profile:{size:1,industry:'',schedule:'',has_remote:false,has_part_time:false},fields:{employer:'Работодатель',employee:'Работник',position:'Должность',salary:'Оклад',dates:'Даты',work_mode:'Режим работы'},states:{queued:'В очереди',extracting:'Распознаётся',review:'Нужна сверка',ready:'Отчёт готов',failed:'Ошибка'},rules:[],ruleKeys:['code','title','severity','condition','assertion','article','source','excerpt','consequence','remedy'],rule:{code:'',title:'',severity:'high',condition:'{}',assertion:'{"field":"document.work_mode","op":"present"}',article:'',source:'https://',excerpt:'',consequence:'',remedy:''}};},
 watch:{
   screen(value){
     const previousHome=document.querySelector('section.home');
     if(previousHome)tasteMoments.then(module=>module.unmountAll(previousHome)).catch(()=>{});
     this.$nextTick(()=>{
       window.scrollTo(0,0);
       const home=document.querySelector('section.home');
       if(value==='home' && home)tasteMoments.then(module=>module.mountAll(home)).catch(()=>{});
     });
   }
 },
 computed:{homeFaq(){return this.faq.filter(item=>item.onHome);}},
 methods:{
 async api(path, options={}){const response=await fetch('/api'+path,options);if(!response.ok){let data=await response.json();throw Error(typeof data.detail==='string'?data.detail:'Проверьте заполнение полей');}return response.json();},
 post(path,data){return this.api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});},
 async attempt(fn){this.error='';try{await fn();}catch(error){this.error=error.message;}},
 async submit(fn){if(this.busy)return;this.busy=true;try{await this.attempt(fn);}finally{this.busy=false;}},
 selectDemoTab(value){this.demoTab=value;this.$nextTick(()=>document.getElementById('tab-'+value)?.focus());},
 async refresh(){if(this.me)this.docs=await this.api('/documents');},
 auth(){this.submit(async()=>{if(this.registering)await this.post('/register',{email:this.email,password:this.password});await this.post('/login',{email:this.email,password:this.password});this.me=await this.api('/me');this.profile=this.me.profile||this.profile;this.screen='workspace';await this.refresh();});},
 logout(){this.attempt(async()=>{await this.post('/logout',{});this.me=null;this.docs=[];this.active=null;this.screen='home';});},
 saveIntake(){this.submit(async()=>{await this.post('/intake',{...this.profile,consent:this.consent});this.saved=true;});},
 async upload(event){
   const files=[...event.target.files];
   event.target.value='';
   if(this.uploading)return;
   this.uploading=true;
   try{
     await this.attempt(async()=>{
       for(const file of files){
         if(file.size>20*1024**2)throw Error('Файл превышает 20 МБ.');
         await this.api('/documents',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-File-Extension':file.name.split('.').pop().toLowerCase()},body:file});
       }
     });
     await this.refresh();
   }catch(error){this.error=error.message;}
   finally{this.uploading=false;}
 },
 open(id){this.attempt(async()=>{const doc=await this.api('/documents/'+id);if(!['ready','review'].includes(doc.state))throw Error(doc.error||'Дождитесь завершения распознавания');this.active=doc;this.uncertain=[];this.screen=doc.state==='ready'?'result':'review';});},
 check(){this.submit(async()=>{await this.post('/documents/'+this.active.id+'/check',{...this.active.extracted,uncertain:this.uncertain});await this.open(this.active.id);await this.refresh();});},
 remove(id){this.attempt(async()=>{await this.api('/documents/'+id,{method:'DELETE'});await this.refresh();});},
 loadRules(){this.attempt(async()=>{this.rules=await this.api('/rules');this.screen='rules';});},
 createRule(){this.attempt(async()=>{await this.post('/rules',{...this.rule,condition:JSON.parse(this.rule.condition),assertion:JSON.parse(this.rule.assertion)});await this.loadRules();});},
 approve(id){this.attempt(async()=>{await this.post('/rules/'+id+'/approve',{});await this.loadRules();});}
 },
 async mounted(){try{this.me=await this.api('/me');this.profile=this.me.profile||this.profile;await this.refresh();}catch{this.error='';}tasteMoments.then(module=>module.mountAll(document)).catch(()=>{});this.timer=setInterval(()=>this.refresh().catch(()=>{}),4000);},
 beforeUnmount(){clearInterval(this.timer);}
}).mount('#app');
