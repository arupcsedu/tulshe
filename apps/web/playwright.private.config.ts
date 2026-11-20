import base from './playwright.config';
export default {...base,testMatch:'backend-private.spec.ts',use:{...base.use,baseURL:'http://localhost:5176'},webServer:undefined};
