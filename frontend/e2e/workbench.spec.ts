import {test,expect} from '@playwright/test';
import {readFile} from 'node:fs/promises';
test('local workbench calculates, invalidates, searches, scans and exports',async({page})=>{
 const errors:string[]=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto('/');await page.getByRole('button',{name:'从外延结构开始'}).click();
 await page.getByRole('button',{name:'单量子阱',exact:true}).click();
 await page.getByRole('button',{name:'运行计算',exact:true}).click();
 await expect(page.getByText('计算结果已更新',{exact:true})).toBeVisible();
 await expect(page.locator('.state-results tbody tr')).toHaveCount(6);
 await page.screenshot({path:'../outputs/工作台预览.png',fullPage:true});
 await page.getByRole('spinbutton',{name:'层厚（nm）',exact:true}).fill('9');await page.getByRole('spinbutton',{name:'层厚（nm）',exact:true}).press('Tab');
 await expect(page.getByText('已过期 · 请重新计算')).toBeVisible();
 await expect(page.locator('.state-results')).toHaveCount(0);
 await page.getByRole('button',{name:'撤销',exact:true}).click();await expect(page.getByRole('spinbutton',{name:'层厚（nm）',exact:true})).toHaveValue('8');
 await page.getByRole('button',{name:'重做',exact:true}).click();await expect(page.getByRole('spinbutton',{name:'层厚（nm）',exact:true})).toHaveValue('9');
 await page.getByRole('button',{name:'反向设计',exact:true}).click();
 await page.getByRole('spinbutton',{name:'每维采样数'}).fill('2');await page.getByRole('spinbutton',{name:'每维采样数'}).press('Tab');
 await page.getByRole('button',{name:/搜索候选（8组）/}).click();
 await expect(page.locator('.candidate').first()).toBeVisible();
 await page.getByRole('button',{name:'扫描设置',exact:true}).click();
 await page.getByRole('spinbutton',{name:'扫描点数'}).fill('3');await page.getByRole('spinbutton',{name:'扫描点数'}).press('Tab');
 await page.getByRole('button',{name:'开始扫描',exact:true}).click();
 await expect(page.locator('.scan-table tbody tr')).toHaveCount(3);
 await page.getByRole('button',{name:'运行计算',exact:true}).click();await expect(page.getByText('计算结果已更新',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'保存',exact:true}).click();
 await page.getByRole('button',{name:/^导出/}).click();const studyDownload=page.waitForEvent('download');await page.getByRole('button',{name:'搜索 / 扫描完整JSON'}).click();const studyFile=await studyDownload;await studyFile.saveAs('../work/study-after-simulation.json');expect(JSON.parse(await readFile('../work/study-after-simulation.json','utf8')).points).toHaveLength(3);
 await page.getByRole('button',{name:/^导出/}).click();const d=page.waitForEvent('download');await page.getByRole('button',{name:'计算数值、SVG与报告包'}).click();await (await d).saveAs('../work/browser-export.zip');
 await page.getByRole('button',{name:'深色模式',exact:true}).click();await page.screenshot({path:'../outputs/深色预览.png',fullPage:true});
 expect(errors).toEqual([]);
});
test('manual sketch stays relative before explicit calibration',async({page})=>{
 await page.goto('/');await page.getByRole('button',{name:'从草图开始'}).click();
 const svg=page.getByRole('img',{name:'草图描线和校准画布'});const b=(await svg.boundingBox())!;
 const point=async(x:number,y:number)=>{await page.mouse.click(b.x+b.width*x,b.y+b.height*y)};
 for(const [x,y] of [[.2,.3],[.4,.3],[.4,.7],[.6,.7],[.6,.3],[.8,.3]])await point(x,y);
 await expect(page.getByText('当前无绝对尺度。填写的建议值不参与定量评分，需人工确认。')).toBeVisible();
 await page.getByRole('button',{name:'两点校准',exact:true}).click();await point(.15,.8);await point(.85,.2);
 await page.getByRole('button',{name:'确认尺度并生成目标曲线'}).click();await expect(page.getByLabel('我已确认目标尺度与单位')).toBeChecked();
});
test('home and workbench fit a narrow screen',async({page})=>{
 await page.setViewportSize({width:390,height:844});await page.goto('/');
 await expect(page.getByRole('button',{name:'从外延结构开始'})).toBeVisible();
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
 await page.getByRole('button',{name:'从外延结构开始'}).click();
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
});

test('classic menus and locked layers remain functional',async({page})=>{
 await page.goto('/');await page.getByRole('button',{name:'从外延结构开始'}).click();
 await page.getByRole('button',{name:'单量子阱',exact:true}).click();
 await page.getByRole('button',{name:'锁定参数',exact:true}).click();await expect(page.getByRole('spinbutton',{name:'层厚（nm）',exact:true})).toBeDisabled();
 await page.getByRole('button',{name:'解锁参数',exact:true}).click();await expect(page.getByRole('spinbutton',{name:'层厚（nm）',exact:true})).toBeEnabled();
 await page.getByText('帮助(H)',{exact:true}).click();await page.locator('.classic-menu[open]').getByRole('button',{name:'材料参数与来源',exact:true}).click();
 await expect(page.getByRole('heading',{name:'材料参数与来源',exact:true})).toBeVisible();
});

test('dragging a layer interface updates adjacent thicknesses',async({page})=>{
 await page.goto('/');await page.getByRole('button',{name:'从外延结构开始'}).click();await page.getByRole('button',{name:'单量子阱',exact:true}).click();
 const plot=page.getByRole('img',{name:'目标及计算能带图'});await expect(plot.locator('.shapelayer path').first()).toBeAttached();
 const point=await plot.evaluate(el=>{const v=el as HTMLElement & {_fullLayout:{xaxis:{_offset:number;l2p:(n:number)=>number};yaxis:{_offset:number;_length:number}}};const b=v.getBoundingClientRect();return {x:b.left+v._fullLayout.xaxis._offset+v._fullLayout.xaxis.l2p(20),y:b.top+v._fullLayout.yaxis._offset+v._fullLayout.yaxis._length*.4}});
 await page.mouse.move(point.x,point.y);await page.mouse.down();await page.mouse.move(point.x+24,point.y,{steps:10});await page.mouse.up();
 await expect.poll(async()=>Number(await page.getByRole('spinbutton',{name:'层厚（nm）',exact:true}).inputValue())).toBeLessThan(8);
 await expect(page.getByText('已过期 · 请重新计算')).toBeVisible();
});
