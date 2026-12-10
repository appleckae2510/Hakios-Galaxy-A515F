#!/usr/bin/env python3
"""Offline tests for installer GPT safety checks. No ADB commands."""
import importlib.util, pathlib,struct,unittest,uuid
p=pathlib.Path(__file__).with_name('a51-install.py')
spec=importlib.util.spec_from_file_location('installer',p)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class GPTTests(unittest.TestCase):
    def make(self):
        ss=4096; cap=1000*ss; h=bytearray(ss); h[:8]=b'EFI PART'
        struct.pack_into('<II',h,8,0x10000,92)
        struct.pack_into('<4Q',h,24,1,999,6,994)
        t=bytearray(4096)
        for i,(name,a,b) in enumerate([('boot',10,20),('darwin',21,900)]):
            e=bytearray(128); e[:16]=uuid.UUID('7c3457ef-0000-11aa-aa11-00306543ecac').bytes_le
            e[16:32]=uuid.UUID(int=i+1).bytes_le
            struct.pack_into('<QQ',e,32,a,b)
            e[56:56+len(name)*2]=name.encode('utf-16-le'); t[i*128:(i+1)*128]=e
        struct.pack_into('<QIII',h,72,2,32,128,m.crc(t))
        struct.pack_into('<I',h,16,m.crc(h[:92]))
        return h,t,ss,cap
    def test_valid(self):
        h,t,ss,cap=self.make()
        meta=m.gpt_header(h,ss,cap)
        self.assertEqual([x[0] for x in m.gpt_entries(t,meta)],['boot','darwin'])
    def test_header_crc(self):
        h,t,ss,cap=self.make();h[24]^=1
        with self.assertRaises(RuntimeError):m.gpt_header(h,ss,cap)
    def test_table_crc(self):
        h,t,ss,cap=self.make();t[32]^=1
        with self.assertRaises(RuntimeError):m.gpt_entries(t,m.gpt_header(h,ss,cap))
    def test_overlap(self):
        h,t,ss,cap=self.make();struct.pack_into('<Q',t,128+32,20)
        struct.pack_into('<I',h,88,m.crc(t));h[16:20]=b'\0'*4;struct.pack_into('<I',h,16,m.crc(h[:92]))
        with self.assertRaisesRegex(RuntimeError,'Overlapping'):m.gpt_entries(t,m.gpt_header(h,ss,cap))
if __name__=='__main__':unittest.main()
