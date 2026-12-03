import unittest
from datetime import date
from bba_permit_search import SEARCH,SearchError,allowed,form_fields,results,merge,collect,detail
FORM='<input type="hidden" name="__VIEWSTATE" value="v"><input type="hidden" name="__EVENTVALIDATION" value="e"><input name="ctl00$cphBody$btnSearch">'
GRID='''<table id="cphBody_gvSearch"><tr><th>PermitNo</th><th>Addr</th><th>PropUse</th><th>Issue Dt</th><th>Contractor</th></tr><tr><td><a href="javascript:PopPermit('12515106');">12515106</a></td><td>450 COUNTY ROAD210 W</td><td>327</td><td>12/19/2025 2:01:26 PM</td><td>PRIVATE CONTACT OMITTED</td></tr></table>'''
class PermitSearchTests(unittest.TestCase):
 def test_allowlist(self):
  for u in ['http://webapp.sjcfl.us/WATSWebX/Permit/SearchPermit.aspx','https://evil.test/SearchPermit.aspx','https://user@webapp.sjcfl.us/WATSWebX/Permit/SearchPermit.aspx','https://webapp.sjcfl.us/WATSWebX/Permit/../login.aspx']:self.assertFalse(allowed(u))
  self.assertTrue(allowed(SEARCH))
 def test_form_state_and_bounded_search(self):
  with self.assertRaises(SearchError):form_fields(FORM,{})
  with self.assertRaises(SearchError):form_fields('',{'address':'210'})
  f=form_fields(FORM,{'project_name':'FORD'},date(2026,12,1),date(2026,12,3));self.assertEqual(f['ctl00$cphBody$txtProjNm'],'FORD');self.assertNotIn('ctl00$cphBody$btnLogin',f);self.assertEqual(f['ctl00$cphBody$TextBoxFromDt'],'11/30/2026')
 def test_safe_fields_no_contact_or_inferred_work_date(self):
  rows,capped=results(GRID,SEARCH.replace('SearchPermit','SearchResults'));self.assertFalse(capped);self.assertEqual(rows[0]['permitNumber'],'12515106');self.assertEqual(rows[0]['permitIssuedDate'],'2025-12-19');self.assertNotIn('PRIVATE',str(rows));self.assertNotIn('projectedStartDate',rows[0])
 def test_cap_detected(self):
  self.assertTrue(results('Maximum record retrieved, List is incomplete.'+GRID,SEARCH)[1])
 def test_unknown_page_never_empty(self):
  with self.assertRaises(SearchError):results('Service unavailable',SEARCH)
 def test_conflicts_rejected(self):
  with self.assertRaises(SearchError):merge([{'permitNumber':'12515106','address':'A'},{'permitNumber':'12515106','address':'B'}])
 def test_truncation_bisects_and_one_day_fails(self):
  class Fake:
   def search(self,c,start,end):return [],start!=end,'hash'
  rows,proof=collect(Fake(),{},date(2026,12,1),date(2026,12,3));self.assertEqual(len(proof),3)
  class Always:
   def search(self,*a):return [],True,'hash'
  with self.assertRaises(SearchError):collect(Always(),{},date(2026,12,1),date(2026,12,1))
 def test_detail_exact_id(self):
  html='Building Permit #12515106<input id="cphBody_txtName" value="Ford Garage"><input id="cphBody_txtPrjAddr" value="450 CR210">'
  self.assertEqual(detail(html,'12515106')['title'],'Ford Garage')
  with self.assertRaises(SearchError):detail(html,'12515107')
 def test_use_and_type_are_real_form_filters(self):
  f=form_fields(FORM,{'permit_type':'1','use_code':'327'},date(2026,12,1),date(2026,12,3))
  self.assertEqual(f['ctl00$cphBody$ddPermitType'],'1');self.assertEqual(f['ctl00$cphBody$ddPU'],'327')
  with self.assertRaises(SearchError):form_fields(FORM,{'permit_type':'999'})
 def test_ignored_use_filter_fails(self):
  class Fake:
   def search(self,*a):return [{'permitNumber':'12515106','useCode':'101'}],False,'hash'
  with self.assertRaises(SearchError):collect(Fake(),{'use_code':'327'})
 def test_exact_county_empty_layout(self):
  html='<input id="cphBody_hidClientIDs" value=""><input name="__VIEWSTATE" value="v">'+''.join('<span id="cphBody_Label%s">status</span>'%n for n in range(1,6))
  self.assertEqual(results(html,SEARCH.replace('SearchPermit','SearchResults')),([],False))
  with self.assertRaises(SearchError):results(html.replace('cphBody_Label5','changed'),SEARCH)
if __name__=='__main__':unittest.main()
