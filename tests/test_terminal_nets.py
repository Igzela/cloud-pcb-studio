import pytest
from kiutils.board import Board
from kiutils.footprint import Footprint, Pad
from kiutils.items.common import Net, Position
from kiutils.items.fpitems import FpText

from cloud_pcb.verify_gate.terminal_nets import audit_terminal_nets, read_terminal_board


@pytest.fixture
def terminal_pair():
    spec = {
        'components': [{'refdes': 'U1', 'pads': [
            {'num': 1, 'net': 'SIG'}, {'num': '1', 'net': 'SIG'}, {'num': '2', 'net': ''},
        ]}],
        'nets': {'SIG': [['U1', '1']]},
    }
    board = Board.create_new()
    net = Net(number=1, name='SIG')
    board.nets = [Net(), net, Net(number=2, name='ALT')]
    component = Footprint(entryName='Module', properties={'Reference': 'U1'})
    component.pads = [
        Pad(number='1', type='smd', shape='rect', size=Position(X=1, Y=1), layers=['F.Cu'], net=net),
        Pad(number='1', type='connect', shape='rect', size=Position(X=1, Y=1), layers=['F.Cu'], net=net),
        Pad(number='2', type='smd', shape='rect', size=Position(X=1, Y=1), layers=['F.Cu'], net=Net()),
    ]
    hole = Footprint(entryName='MountingHole', pads=[Pad(type='np_thru_hole')])
    board.footprints = [component, hole]
    return spec, board


def test_serialized_matching_terminals_keep_physical_pad_multiplicity(terminal_pair, tmp_path):
    spec, board = terminal_pair
    board.footprints[0].properties.clear()
    board.footprints[0].graphicItems = [FpText(type='reference', text='U1')]
    path = tmp_path / 'board.kicad_pcb'
    board.to_file(str(path))
    result = audit_terminal_nets(read_terminal_board(path), spec)
    assert result == dict(status='PASS', expected_count=2, observed_count=2, missing=[], unexpected=[], issues=[])


@pytest.mark.parametrize(('change', 'unexpected'), [
    ('remove', []),
    ('unassign', []),
    ('rename', [dict(ref='U1', pin='9', net='SIG', count=1)]),
    ('rename_component', [dict(ref='U2', pin='1', net='SIG', count=2)]),
    ('relabel', [dict(ref='U1', pin='1', net='ALT', count=2)]),
    ('copy', [dict(ref='U1', pin='1', net='SIG', count=1)]),
])
def test_terminal_difference_reports_exact_missing_and_unexpected_occurrences(terminal_pair, change, unexpected):
    spec, board = terminal_pair
    pads = board.footprints[0].pads
    if change == 'remove':
        pads.pop(1)
    elif change == 'unassign':
        pads[1].net = None
    elif change == 'rename':
        pads[1].number = '9'
    elif change == 'rename_component':
        board.footprints[0].properties['Reference'] = 'U2'
    elif change == 'relabel':
        for pad in pads[:2]:
            pad.net = board.nets[2]
    else:
        pads.append(pads[1])
    result = audit_terminal_nets(board, spec)
    count = 2 if change in ('rename_component', 'relabel') else 1
    assert result['status'] == 'FAIL'
    assert result['missing'] == ([] if change == 'copy' else [dict(ref='U1', pin='1', net='SIG', count=count)])
    assert result['unexpected'] == unexpected


@pytest.mark.parametrize('change', ['net_number', 'net_name', 'net_zero', 'table', 'via_pad', 'paste', 'reference', 'spec'])
def test_ambiguous_or_unsupported_assigned_labels_stay_unknown(terminal_pair, change):
    spec, board = terminal_pair
    footprint = board.footprints[0]
    pad = footprint.pads[0]
    if change == 'net_number':
        pad.net = Net(number=9, name='SIG')
    elif change == 'net_name':
        pad.net = Net(number=2, name='SIG')
    elif change == 'net_zero':
        pad.net = Net(number=0, name='SIG')
    elif change == 'table':
        board.nets.append(Net(number=1, name='ALT'))
    elif change == 'via_pad':
        pad.type = 'np_thru_hole'
    elif change == 'paste':
        pad.layers = ['F.Paste']
    elif change == 'reference':
        footprint.graphicItems = [FpText(type='reference', text='U2')]
    else:
        spec['nets']['SIG'] = [['U1', '2']]
    result = audit_terminal_nets(board, spec)
    assert result['status'] == 'UNKNOWN' and result['issues']


def test_reader_rejects_overwritten_net_tokens_even_if_last_matches(terminal_pair, tmp_path):
    _, board = terminal_pair
    path = tmp_path / 'board.kicad_pcb'
    board.to_file(str(path))
    text = path.read_text()
    # Patch the first pad token, not the net table.
    header, pads = text.split('(pad ', 1)
    content = pads.replace('(net 1 "SIG")', '(net 2 "ALT") (net 1 "SIG")', 1)
    assert content != pads
    path.write_text(header + '(pad ' + content)
    with pytest.raises(ValueError, match='repeated saved pad net field'):
        read_terminal_board(path)
