import {deflateSync} from 'node:zlib';
import {test,expect} from '@playwright/test';
function png():Buffer {
 const crc=(buffer:Buffer)=>{let c=0xffffffff;for(const b of buffer){c^=b;for(let n=0;n<8;n++)c=(c>>>1)^((c&1)?0xedb88320:0);}return (c^0xffffffff)>>>0;};
 const chunk=(type:string,data:Buffer)=>{const name=Buffer.from(type),length=Buffer.alloc(4),sum=Buffer.alloc(4);length.writeUInt32BE(data.length);sum.writeUInt32BE(crc(Buffer.concat([name,data])));return Buffer.concat([length,name,data,sum]);};
 const header=Buffer.alloc(13);header.writeUInt32BE(16,0);header.writeUInt32BE(16,4);header[8]=8;header[9]=2;
 const rows=Buffer.concat(Array.from({length:16},(_,y)=>Buffer.concat([Buffer.from([0]),Buffer.from(Array.from({length:48},(_,n)=>n%3===0?120+y*4:n%3===1?170:90))])));
 return Buffer.concat([Buffer.from([137,80,78,71,13,10,26,10]),chunk('IHDR',header),chunk('IDAT',deflateSync(rows)),chunk('IEND',Buffer.alloc(0))]);
}
test('real project editor saves a revision, captions a still and produces a quarantined MP4 export',async({page})=>{
 test.setTimeout(60000);await page.goto('/');await page.getByRole('button',{name:'Connect workspace',exact:true}).click();await page.getByRole('button',{name:/Alice/}).click();await expect(page.getByLabel('Model')).toBeEnabled();
 const name=`Editor ${Date.now()}`;await page.getByRole('button',{name:'Projects',exact:true}).click();await page.getByLabel('Project name',{exact:true}).fill(name);await page.getByRole('button',{name:'New project',exact:true}).click();await expect(page.getByRole('button',{name:new RegExp(name)})).toBeVisible();
 await page.getByRole('button',{name:'Create',exact:true}).first().click();
 await page.getByLabel('Attach a file',{exact:true}).setInputFiles({name:'editor-pixel.png',mimeType:'image/png',buffer:png()});
 await expect(page.locator('.attachment').filter({hasText:'editor-pixel'})).toContainText('ready');
 await page.getByRole('button',{name:'Projects',exact:true}).click();await page.getByRole('button',{name:new RegExp(name)}).click();await page.getByRole('button',{name:'Add to timeline',exact:true}).click();await page.getByLabel('Clip 1 duration').fill('1');await page.getByRole('button',{name:'Add caption',exact:true}).click();await page.getByLabel('Caption 1',{exact:true}).fill('A saved caption');await page.getByRole('button',{name:'Save timeline',exact:true}).click();await expect(page.getByRole('status').filter({hasText:'Saved timeline revision'})).toBeVisible();await expect(page.locator('.export-controls')).toContainText('5 credits maximum');await page.getByRole('button',{name:'Export',exact:true}).click();await expect(page.getByRole('region',{name:'Job result'})).toContainText('Ready',{timeout:45000});await expect(page.getByLabel('Generated video preview')).toBeVisible();await expect(page.getByRole('button',{name:'Get download'})).toBeVisible();
});
