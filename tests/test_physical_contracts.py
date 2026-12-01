import unittest
from waterlab.common import DAY
from waterlab.engines import balance,port,coupled_input
from waterlab.ef5_grid import geometry
from waterlab.river_native import channel_input

class PhysicalContracts(unittest.TestCase):
    def test_balanced_volume(self):
        row={"before_m3":100,"after_m3":105,"input_m3":10,"output_m3":4,"loss_m3":1}
        self.assertEqual(balance([row])["max_balance_error_m3"],0)
        with self.assertRaises(ValueError):balance([{**row,"after_m3":109}])
    def test_port_refuses_incompatible_unit_and_length(self):
        p=port([2.0]*30);self.assertEqual(coupled_input(p),[2.0]*30)
        with self.assertRaises(ValueError):coupled_input({**p,"unit":"m3/s"})
        with self.assertRaises(ValueError):coupled_input({**p,"interval_seconds":DAY//2})
        with self.assertRaises(ValueError):coupled_input({**p,"values":[2.0]*29})
    def test_raster_grammar(self):
        for layout in ("comb","convergent"):
            cells,out,edges,ranks,fam=geometry(5,6,layout)
            self.assertEqual(len(cells),30);self.assertEqual(len(edges),29);self.assertEqual(fam[out],30)
    def test_channel_graph(self):
        for layout in ("chain","confluence"):
            args={"reach_count":5,"reach_length_m":200.0,"bed_slope":.002,"bottom_width_m":6.0,"manning_n":.032,"peak_inflow_m3s":3.0,"layout":layout}
            inp,top,forcing=channel_input(args)
            self.assertEqual(len(top["edges"]),5)
            self.assertEqual(inp,channel_input(args)[0])
if __name__=="__main__":unittest.main()
