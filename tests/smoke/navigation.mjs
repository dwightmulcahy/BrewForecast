// Exercise the real grouped navigation, rather than forcing hidden controls.
const groups={Forecasts:'Planning',Production:'Planning',Inventory:'Stock',Beers:'Stock','Historical sales':'Sales','Historical import':'Sales','POS monitor':'POS','POS mappings':'POS',Logs:'System'};
export async function openView(page,name) {
  const nav=page.getByRole('navigation',{name:'Brewery operations'});
  const group=groups[name];
  if(group) {
    const summary=nav.getByText(group,{exact:true});
    if(!(await summary.locator('..').getAttribute('open')!==null)) await summary.click();
  }
  await nav.getByRole('button',{name,exact:true}).click();
}
