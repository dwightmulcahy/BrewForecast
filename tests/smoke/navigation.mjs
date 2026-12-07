// Exercise the real grouped navigation, rather than forcing hidden controls.
const groups={Forecasts:'Beers & Inventory',Inventory:'Beers & Inventory',Beers:'Settings','Historical sales':'Analytics','Historical import':'Settings','POS monitor':'Settings','POS mappings':'Settings',Logs:'Settings'};
export async function openView(page,name) {
  const nav=page.getByRole('navigation',{name:'Brewery operations'});
  const group=groups[name];
  if(group) {
    const summary=nav.getByText(group,{exact:true});
    if(!(await summary.locator('..').getAttribute('open')!==null)) await summary.click();
  }
  await nav.getByRole('button',{name:name==='Overview'?'Dashboard':name,exact:true}).click();
}
