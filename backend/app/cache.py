"""Bounded LRU of serialized immutable values; callers receive fresh objects."""
from collections import OrderedDict
import json,sys,threading

class ResultCache:
    def __init__(self,max_entries=32,max_bytes=134217728):
        if max_entries<1 or max_bytes<1:raise ValueError('缓存上限必须为正')
        self.max_entries=max_entries;self.max_bytes=max_bytes;self.data=OrderedDict();self.bytes_used=0;self.hits=0;self.misses=0;self.lock=threading.RLock()
    @property
    def entry_count(self):return len(self.data)
    def get(self,key):
        with self.lock:
            if key not in self.data:self.misses+=1;return None
            blob,size=self.data.pop(key);self.data[key]=(blob,size);self.hits+=1
        return json.loads(blob)
    def put(self,key,value):
        blob=json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode();size=sys.getsizeof(blob)+sys.getsizeof(key)+96
        with self.lock:
            if key in self.data:self.bytes_used-=self.data.pop(key)[1]
            if size>self.max_bytes:return
            self.data[key]=(blob,size);self.bytes_used+=size
            while len(self.data)>self.max_entries or self.bytes_used>self.max_bytes:self.bytes_used-=self.data.popitem(last=False)[1][1]
    def clear(self):
        with self.lock:self.data.clear();self.bytes_used=0;self.hits=self.misses=0

physics_cache=ResultCache()
