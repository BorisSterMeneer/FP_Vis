"""Generate extended TEST-ONLY flight plan test data. Not for operational use."""
import json, math, re, os, copy
from lxml import etree
OUT=os.path.dirname(os.path.abspath(__file__))
NS={'ffice':'http://www.fixm.aero/app/ffice/1.1','fb':'http://www.fixm.aero/base/4.3','fx':'http://www.fixm.aero/flight/4.3'}
FX='{%s}'%NS['fx']; FB='{%s}'%NS['fb']
R_NM=3440.065
def gc_nm(a,b):
    la1,lo1,la2,lo2=map(math.radians,(a[0],a[1],b[0],b[1]))
    h=math.sin((la2-la1)/2)**2+math.cos(la1)*math.cos(la2)*math.sin((lo2-lo1)/2)**2
    return 2*R_NM*math.asin(math.sqrt(h))
def dest_pt(p,brg,dist_nm):
    la,lo=map(math.radians,p); b=math.radians(brg); d=dist_nm/R_NM
    la2=math.asin(math.sin(la)*math.cos(d)+math.cos(la)*math.sin(d)*math.cos(b))
    lo2=lo+math.atan2(math.sin(b)*math.sin(d)*math.cos(la),math.cos(d)-math.sin(la)*math.sin(la2))
    return round(math.degrees(la2),5),round(math.degrees(lo2),5)
expected={}
def w(path,txt):
    full=os.path.join(OUT,path); os.makedirs(os.path.dirname(full),exist_ok=True); open(full,'w').write(txt)

# ---------- fictitious navdata for edge cases ----------
P={'ZZAAA':(54.0,3.0),'ZZBBB':(54.5,3.0),'ZZCCC':(55.0,3.0),'ZZDDD':(55.5,3.0)}
nav={'_note':'FICTITIOUS test navdata. All names start with ZZ and do not correspond to real waypoints. Area: North Sea. TEST-ONLY.',
 'points':{k:[{'type':'fix','lat':v[0],'lon':v[1]}] for k,v in P.items()},
 'airways':{'Y999':['ZZAAA','ZZBBB','ZZCCC','ZZDDD']},'procedures':{}}
nav['points']['ZZDUP']=[{'type':'fix','lat':-33.9,'lon':151.2},{'type':'fix','lat':54.75,'lon':3.5}]
w('navdata/test_fictitious_navdata.json',json.dumps(nav,indent=2))
DEP='DEP/5330N00300E'; DST='DEST/5600N00300E'
def fpl(cs,rules,route,extra=''):
    return f"(FPL-{cs}-{rules}G\n-A320/M-SDFGIRWY/S\n-ZZZZ1200\n-{route}\n-ZZZZ0130\n-{DEP} {DST} DOF/261215 {extra}RMK/TEST ONLY FICTITIOUS ROUTE)\n"
dep=(53.5,3.0); dst=(56.0,3.0)
def pts(*names): return [ {'name':n,'lat':P[n][0],'lon':P[n][1]} for n in names]
cases={
 'e01_airway_forward': ('ZZT01','I','N0400F250 ZZAAA Y999 ZZDDD',
     dict(resolved=['ZZZZ(DEP)','ZZAAA','ZZBBB','ZZCCC','ZZDDD','ZZZZ(DEST)'],airway_expanded={'Y999':['ZZBBB','ZZCCC']},warnings=0)),
 'e02_airway_reverse': ('ZZT02','I','N0400F250 ZZDDD Y999 ZZAAA',
     dict(resolved=['ZZZZ(DEP)','ZZDDD','ZZCCC','ZZBBB','ZZAAA','ZZZZ(DEST)'],airway_expanded={'Y999':['ZZCCC','ZZBBB']},warnings=0)),
 'e03_speed_level_change': ('ZZT03','I','N0400F250 ZZAAA DCT ZZBBB/N0420F310 DCT ZZCCC',
     dict(initial={'speed_kt':400,'level_ft':25000},changes=[{'at':'ZZBBB','speed_kt':420,'level_ft':31000}],warnings=0)),
 'e04_bearing_distance': ('ZZT04','I','N0400F250 ZZAAA DCT ZZBBB090030 DCT ZZCCC',
     dict(derived_point={'token':'ZZBBB090030','lat':dest_pt(P['ZZBBB'],90,30)[0],'lon':dest_pt(P['ZZBBB'],90,30)[1],'tolerance_deg':0.01},
          warnings_contain=['magnetic variation ignored'])),
 'e05_duplicate_name': ('ZZT05','I','N0400F250 ZZAAA DCT ZZDUP DCT ZZCCC',
     dict(chosen={'ZZDUP':{'lat':54.75,'lon':3.5}},note='ZZDUP exists twice; the one near the previous point must be chosen')),
 'e06_unknown_point': ('ZZT06','I','N0400F250 ZZAAA DCT ZZXXX DCT ZZCCC',
     dict(resolved=['ZZZZ(DEP)','ZZAAA','ZZCCC','ZZZZ(DEST)'],unresolved=['ZZXXX'],gap_between=['ZZAAA','ZZCCC'])),
 'e07_ifr_to_vfr': ('ZZT07','Y','N0400F250 ZZAAA DCT ZZBBB VFR DCT ZZCCC',
     dict(flight_rules='Y',rules_change={'at':'ZZBBB','to':'VFR'})),
 'e08_truncated': ('ZZT08','I','N0400F250 ZZAAA DCT ZZBBB T',
     dict(resolved=['ZZZZ(DEP)','ZZAAA','ZZBBB'],truncated=True,note='route ends at ZZBBB; destination drawn only as marker, no segment')),
 'e09_metric_units': ('ZZT09','I','K0750S1000 ZZAAA DCT ZZCCC',
     dict(initial={'speed_mps':round(750/3.6,2),'level_m':10000})),
 'e10_mach': ('ZZT10','I','M082F350 ZZAAA DCT ZZCCC',
     dict(initial={'mach':0.82,'level_ft':35000},note='Mach kept as Mach; no TAS conversion required in MVP')),
 'e11_coordinates_7_and_11': ('ZZT11','I','N0400F250 54N003E DCT 5430N00315E DCT 55N003E',
     dict(resolved_coords=[[54.0,3.0],[54.5,3.25],[55.0,3.0]],warnings=0)),
}
for name,(cs,rules,route,exp) in cases.items():
    w(f'fpl2012/edge/{name}.fpl',fpl(cs,rules,route))
    exp.update(file=f'fpl2012/edge/{name}.fpl',navdata='navdata/test_fictitious_navdata.json',
               dep_zzzz={'lat':53.5,'lon':3.0},dest_zzzz={'lat':56.0,'lon':3.0})
    expected[name]=exp

# ---------- malformed / wrong inputs ----------
w('malformed/m01_missing_item16.fpl',"(FPL-ZZM01-IG\n-A320/M-SDFGIRWY/S\n-ZZZZ1200\n-N0400F250 ZZAAA DCT ZZCCC\n-DEP/5330N00300E RMK/TEST)\n")
w('malformed/m02_not_a_flightplan.txt',"This is just a text file, not a flight plan.\n")
src=open(f'{OUT}/fixm/EDDM-EDDL_UFO001_FFP.xml').read()
w('malformed/m03_truncated.xml',src[:len(src)//2])
w('malformed/m04_other_xml.xml','<?xml version="1.0"?>\n<catalog xmlns="urn:example:not-fixm"><item>hello</item></catalog>\n')
for k,v in {'m01_missing_item16':'parse error naming the missing item, no crash','m02_not_a_flightplan':'unknown format error','m03_truncated':'XML syntax error with line number, no crash','m04_other_xml':'"not a FIXM document" error'}.items():
    expected[k]={'file':f'malformed/{k}.'+('fpl' if k=='m01_missing_item16' else 'txt' if k=='m02_not_a_flightplan' else 'xml'),'expect':v}

# ---------- FIXM variants of the official example ----------
doc=etree.fromstring(src.encode())
v=copy.deepcopy(doc)
for alt in v.iter(FB+'altitude'):
    alt.set('uom','FT'); alt.text=f"{float(alt.text)/0.3048:.1f}"
for c in v.iter():
    if isinstance(c,etree._Comment) and 'NOT FOR' in c.text: pass
w('fixm/variants/f01_altitudes_in_feet.xml',etree.tostring(v,encoding='unicode'))
expected['f01_altitudes_in_feet']={'file':'fixm/variants/f01_altitudes_in_feet.xml','expect':'identical to case 1 after unit normalisation; every altitude within 0.1 m of case 1'}
v=copy.deepcopy(doc)
import datetime as dt
t0=dt.datetime(2024,6,20,0,10,tzinfo=dt.timezone.utc)
def dur(s):
    m=re.match(r'P(?:\d+Y)?(?:\d+M)?(?:\d+D)?T(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?',s); h,mi,se=m.groups()
    return int(h or 0)*3600+int(mi or 0)*60+float(se or 0)
for rel in list(v.iter(FX+'relativeTimeFromInitialPredictionPoint')):
    t=(t0+dt.timedelta(seconds=dur(rel.text))).strftime('%Y-%m-%dT%H:%M:%SZ')
    par=rel.getparent(); par.remove(rel); a=etree.SubElement(par,FX+'absoluteTime'); a.text=t
w('fixm/variants/f02_all_absolute_times.xml',etree.tostring(v,encoding='unicode'))
expected['f02_all_absolute_times']={'file':'fixm/variants/f02_all_absolute_times.xml','expect':'identical times to case 1 (last point 2024-06-20T01:02:26Z)'}

# ---------- Amsterdam case: EHAM -> LFPG, coordinate-only route ----------
EHAM=(52.308056,4.764167,-3.0); LFPG=(49.009722,2.547778,119.0)   # ARP + elevation (m), public reference data, approximate
wps=[(52.0,4.5),(51.0,4.0),(50.5,3.5),(49.75,3.0)]
tok=['5200N00430E','51N004E','5030N00330E','4945N00300E']
route='N0420F300 DCT '+' DCT '.join(tok)
w('fpl2012/EHAM-LFPG_TST100.fpl',f"(FPL-TST100-IS\n-A320/M-SDFGIRWY/S\n-EHAM0900\n-{route}\n-LFPG0036 LFPO\n-PBN/A1B1D1O1S1 DOF/261215 REG/PHTST OPR/TST RMK/TEST ONLY SYNTHETIC FLIGHT)\n")
# synthetic trajectory
path=[('EHAM',EHAM[0],EHAM[1])]+[(None,a,b) for a,b in wps]+[('LFPG',LFPG[0],LFPG[1])]
cum=[0.0]
for i in range(1,len(path)): cum.append(cum[-1]+gc_nm(path[i-1][1:],path[i][1:]))
total=cum[-1]; cruise_ft=30000; climb_nm=(cruise_ft-EHAM[2]/0.3048)/400; desc_nm=(cruise_ft-LFPG[2]/0.3048)/318
if climb_nm+desc_nm>total:
    raise SystemExit('route too short for profile')
def alt_m(d):
    if d<=climb_nm: return EHAM[2]+d*400*0.3048
    if d>=total-desc_nm: return LFPG[2]+(total-d)*318*0.3048
    return cruise_ft*0.3048
print('EHAM-LFPG total NM',round(total,1),'climb',round(climb_nm,1),'desc',round(desc_nm,1))
gs=lambda d: 250 if alt_m(d)<3048 else 420
# time by integrating 1 NM steps
def t_at(d):
    s=0.0;x=0.0
    while x<d: step=min(1.0,d-x); s+=step/gs(x)*3600; x+=step
    return s
pts_out=[(n,a,b,cum[i],alt_m(cum[i]),t_at(cum[i]),[] ) for i,(n,a,b) in enumerate(path)]
# insert TOC/TOD
def interp(d):
    for i in range(1,len(path)):
        if cum[i]>=d:
            f=(d-cum[i-1])/(cum[i]-cum[i-1]); return path[i-1][1]+f*(path[i][1]-path[i-1][1]),path[i-1][2]+f*(path[i][2]-path[i-1][2])
for d,prop in ((climb_nm,'TOP_OF_CLIMB'),(total-desc_nm,'TOP_OF_DESCENT')):
    la,lo=interp(d); pts_out.append((None,la,lo,d,alt_m(d),t_at(d),[prop]))
pts_out.sort(key=lambda p:p[3])
ff=copy.deepcopy(doc)
fl=ff.find('ffice:flight',NS)
def set_(path,val):
    e=fl.find(path,NS); e.text=val
set_('fx:aircraft/fx:aircraftType/fx:icaoAircraftTypeDesignator','A320')
set_('fx:aircraft/fx:registration','PHTST')
set_('fx:aircraft/fx:capabilities/fx:navigation/fx:performanceBasedCode','A1 B1 D1 O1 S1')
# equipment must match the FPL2012 of this case: item 10 SDFGIWY/S, no DAT/ SUR/
cap=fl.find('fx:aircraft/fx:capabilities',NS)
com=cap.find('fx:communication',NS)
for tag in ('fx:datalinkCommunicationCapabilityCode','fx:otherDatalinkCapabilities'):
    e=com.find(tag,NS); com.remove(e)
com.find('fx:communicationCapabilityCode',NS).text='Y'
cap.find('fx:navigation/fx:navigationCapabilityCode',NS).text='D F G I W'
etree.SubElement(cap.find('fx:navigation',NS),FX+'otherNavigationCapabilities').text='R'
sur=cap.find('fx:surveillance',NS)
sur.remove(sur.find('fx:otherSurveillanceCapabilities',NS))
sur.find('fx:surveillanceCapabilityCode',NS).text='S'

set_('fx:arrival/fx:destinationAerodrome/fb:locationIndicator','LFPG')
set_('fx:arrival/fx:destinationAerodromeAlternate/fb:locationIndicator','LFPO')
set_('fx:departure/fx:departureAerodrome/fb:locationIndicator','EHAM')
set_('fx:departure/fx:estimatedOffBlockTime','2026-12-15T09:00:00Z')
set_('fx:flightIdentification/fx:aircraftIdentification','TST100')
set_('fx:flightIdentification/fx:iataFlightDesignator/fx:iataOperatorCode','TS')
set_('fx:flightIdentification/fx:iataFlightDesignator/fx:flightNumber','100')
set_('fx:operator/fb:designatorIcao','TST')
set_('fx:remarks','TEST ONLY SYNTHETIC FLIGHT')
fl.find('fx:flightIdentification/fx:gufi',NS).set('namespaceIdentifier','TST')
fl.find('fx:flightIdentification/fx:gufi',NS).text='00000000-0000-4000-8000-000000000100'
des=fl.find('fx:routeTrajectoryGroup/fx:desired',NS)
tmpl_first,tmpl_mid=[copy.deepcopy(e) for e in des.findall('fx:element',NS)[:2]]
for e in des.findall('fx:element',NS): des.remove(e)
ri=des.find('fx:routeInformation',NS); idx=list(des).index(ri)
t_off=dt.datetime(2026,12,15,9,10,tzinfo=dt.timezone.utc)
for i,(n,la,lo,d,am,ts,props) in enumerate(pts_out):
    e=copy.deepcopy(tmpl_first)
    e.find('fx:alongRouteDistance',NS).text=f"{d*1852:.0f}.0"
    sp=e.find('fx:elementStartPoint',NS)
    if n: sp.find('fb:aerodromeReferencePoint/fb:locationIndicator',NS).text=n
    else: e.remove(sp)
    p4=e.find('fx:point4D',NS)
    p4.find('fx:level/fb:altitude',NS).text=f"{am:.1f}"
    p4.remove(p4.find('fx:metData',NS))
    pp=p4.find('fx:pointProperty',NS)
    if props: pp.find('fx:propertyType',NS).text=props[0]
    elif n: pass
    else: p4.remove(pp)
    p4.find('fx:position/fb:pos',NS).text=f"{la} {lo}"
    tm=p4.find('fx:time',NS); [tm.remove(c) for c in list(tm)]
    if i==0: a=etree.SubElement(tm,FX+'absoluteTime'); a.text=t_off.strftime('%Y-%m-%dT%H:%M:%SZ')
    else:
        s=int(round(ts)); a=etree.SubElement(tm,FX+'relativeTimeFromInitialPredictionPoint'); a.text=f"P0Y0M0DT{s//3600}H{s%3600//60}M{s%60}S"
    rd=e.find('fx:routeDesignatorToNextElement',NS)
    if i==len(pts_out)-1: e.remove(rd)
    else:
        [rd.remove(c) for c in list(rd)]; o=etree.SubElement(rd,FX+'otherRouteDesignator'); o.text='DIRECT'
    des.insert(idx,e); idx+=1
ri.find('fx:cruisingLevel/fb:flightLevel',NS).text='300'
ri.find('fx:cruisingSpeed',NS).text='420.0'
ri.find('fx:totalEstimatedElapsedTime',NS).text='P0Y0M0DT0H36M0S'
des.find('fx:takeoffMass',NS).text='65000.0'
ff.find('ffice:uniqueMessageIdentifier',NS).text='00000000-0000-4000-8000-0000000001aa'
xml=etree.tostring(ff,encoding='unicode')
xml='<!-- SYNTHETIC TEST FILE derived from the structure of FIXM CCB example C-4 (Copyright (c) 2024 Members of the FIXM CCB, BSD licence). NOT FOR OPERATIONAL USE. Trajectory, times and profile are synthetic. Validate against FFICE-Msg-1.1.0 FiledFlightPlan.xsd. -->\n'+xml
w('fixm/EHAM-LFPG_TST100_FFP.xml',xml)
expected['a01_EHAM_LFPG']={'fpl':'fpl2012/EHAM-LFPG_TST100.fpl','fixm':'fixm/EHAM-LFPG_TST100_FFP.xml',
 'navdata':'navdata/test_airports.json',
 'airports':{'EHAM':{'lat':EHAM[0],'lon':EHAM[1],'elev_m':EHAM[2]},'LFPG':{'lat':LFPG[0],'lon':LFPG[1],'elev_m':LFPG[2]}},
 'fpl_resolved_coords':[[52.0,4.5],[51.0,4.0],[50.5,3.5],[49.75,3.0]],
 'capabilities':{'standard':True,'comm':['Y'],'datalink':[],'nav':['D','F','G','I','R','W'],'pbn':['A1','B1','D1','O1','S1'],'surveillance':['S'],'other_datalink':None,'other_surveillance':None},
 'capabilities_equal_fpl_fixm':True,
 'fixm_points':len(pts_out),'fixm_unnamed_points':sum(1 for p in pts_out if not p[0]),
 'fixm_toc_nm':round(climb_nm,1),'fixm_tod_nm':round(total-desc_nm,1),'total_distance_nm':round(total,1),
 'diff':'same horizontal waypoints; FPL2012 has no TOC/TOD and estimated profile; FIXM has synthetic profile; FIXM-only fields: GUFI, IATA designator, takeoffMass',
 'note':'Route uses coordinate waypoints only, so FPL2012 needs no navdata apart from the two airports.'}

# ---------- test airports (approximate reference points, TEST-ONLY) ----------
airports={'_note':'TEST-ONLY airport reference points. EDDM/EDDL taken from FIXM example C-4; others approximate public values. Not for operational use. elev_m = aerodrome elevation.',
 'points':{'EHAM':{'type':'airport','lat':52.308056,'lon':4.764167,'elev_m':-3.0},
           'LFPG':{'type':'airport','lat':49.009722,'lon':2.547778,'elev_m':119.0},
           'LFPO':{'type':'airport','lat':48.723333,'lon':2.379444,'elev_m':89.0},
           'EDDM':{'type':'airport','lat':48.35378333,'lon':11.78608611,'elev_m':441.0},
           'EDDL':{'type':'airport','lat':51.280925,'lon':6.75731111,'elev_m':41.0},
           'EDDG':{'type':'airport','lat':52.134642,'lon':7.684833,'elev_m':48.0}},
 'airways':{},'procedures':{}}
w('navdata/test_airports.json',json.dumps(airports,indent=2))
w('expected_results.json',json.dumps(expected,indent=2))
print('cases:',len(expected))
