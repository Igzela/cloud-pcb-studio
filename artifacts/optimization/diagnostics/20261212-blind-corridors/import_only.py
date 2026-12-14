"""FastRoute import probe. All net classes excluded from autorouting."""
from seed import fixture, prepare_protected_seed, _parse_sexpr, _section, sha256, json, sys, Path

run, out = map(Path, sys.argv[1:])
folder = Path(__file__).parent
seeds = json.loads((folder/'seed.json').read_text())
for case, info in json.loads((folder/'screen.json').read_text()).items():
    for record in seeds[case]:
        net = record['net']
        row, = [r for r in info['candidates'] if r['net']==net and r['0.16']['count']]
        design = (run/case/'board.dsn').read_text()
        session = fixture(net,row['layer'],record['width'],row['0.16']['points'])
        locked,_,_,_ = prepare_protected_seed(design,session,{net})
        parsed, = _parse_sexpr(design)
        classes = ','.join(item[1] for item in _section(parsed,'network')[1:] if item[0]=='class')
        for arm, text in [('source',design),('locked',locked)]:
            if sha256(text.encode()).hexdigest()!=record[arm]:
                raise ValueError('DSN drift')
            p = out/case/arm
            p.mkdir(parents=True)
            (p/'board.dsn').write_text(text)
            (p/'classes').write_text(classes)
