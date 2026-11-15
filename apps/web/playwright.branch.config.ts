import base from './playwright.config';
export default {...base,testMatch:'backend-branch.spec.ts',use:{...base.use,baseURL:'http://localhost:5174'},webServer:undefined};
