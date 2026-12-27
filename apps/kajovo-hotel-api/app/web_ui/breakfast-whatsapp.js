import {t,locale} from './i18n.js';
import {api} from './api.js';
import {el,field,button,panel,notice,formData,showError} from './ui.js';

import {renderSettings} from './breakfast-view.js';
const path='api/v1/admin/settings/breakfast-whatsapp';
export function breakfastWhatsappSettings(ctx,main){
 const request=(op,body)=>op==='save'?api(path,{method:'PUT',body}):api(op==='preview'?path+'/preview':path);
 return renderSettings({el,field,button,panel,notice,formData,showError,t,locale,request},ctx,main);
}
