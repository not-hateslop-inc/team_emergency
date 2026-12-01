import math
import re
from .storage import digest
from .analysis_scope import in_analysis_scope


def chunks(doc,settings):
    if doc.analysis_status.startswith('EXCLUDED') or not in_analysis_scope(doc):return
    # Group short blocks/rows while retaining every original location for citations.
    budget=settings.integer('CHUNK_SIZE_TOKENS',1200)
    size=max(120,settings.integer('ANALYSIS_CHUNK_CHARACTERS',budget))
    parts=[];length=0;index=0
    def pack(items,number):
        text='\n'.join('['+p['location']+'] '+p['text'] for p in items)
        return {'chunk_id':digest(doc.source_id+str(number)+doc.content_hash+digest(text))[:24],
                'source_id':doc.source_id,'title':doc.title,'location':items[0]['location'],
                'parts':list(items),'text':text,'platform':doc.platform,'source_url':doc.url,
                'column_headers':doc.metadata.get('column_headers',{}),'collection_completeness':doc.metadata.get('completeness',{})}
    for segment in doc.segments:
        allowed=doc.metadata.get('analysis_locations')
        if allowed is not None and segment.location not in allowed:continue
        for start in range(0,len(segment.text),size):
            value=segment.text[start:start+size]
            if parts and length+len(value)>size:
                yield pack(parts,index);index+=1;parts=[];length=0
            parts.append({'location':segment.location,'offset':start,'text':value});length+=len(value)
    if parts:yield pack(parts,index)


class HybridSearch:
    def __init__(self,s,store,state,provider=None):
        self.s,self.store,self.state,self.provider=s,store,state,provider
        self.chunks=[c for d in store.documents() if d.access_status=='FETCHED' and not d.metadata.get('analysis_reuse',{}).get('complete') for c in chunks(d,s)]
        self.vectors={}
        self.corpus_version=digest('|'.join(sorted(c['chunk_id'] for c in self.chunks)))
        self.query_cache={}
        from .graph import build_graph
        graph=build_graph([d for d in store.documents() if in_analysis_scope(d)],state)
        self.graph_edges=graph['edges']
        self.node_sources={n['id']:n.get('source_id',n['id']) for n in graph['nodes']}

    def index(self):
        if not self.provider or not self.s.flag('ENABLE_VECTOR_SEARCH',True):return
        public={d.source_id for d in self.store.documents() if d.metadata.get('public')}
        eligible=[c for c in self.chunks if c['source_id'] in public]
        for start in range(0,len(eligible),32):
            batch=eligible[start:start+32];vectors=self.provider.embed([c['text'] for c in batch])
            for chunk,vector in zip(batch,vectors):self.vectors[chunk['chunk_id']]=vector
        self.state['vector_model']=self.s.get('EMBEDDING_MODEL')

    def search(self,query,k=None,department=None,embedding=True):
        k=k or self.s.integer('RAG_TOP_K',12)
        cache_key=(query,k,department,embedding,self.corpus_version)
        if cache_key in self.query_cache:return self.query_cache[cache_key]
        terms=set(re.findall(r'\w+',query.casefold()))
        scored={}
        for c in self.chunks:
            if department and department not in c['text']+' '+c['title']:continue
            if self.s.flag('ENABLE_KEYWORD_SEARCH',True):
                words=set(re.findall(r'\w+',(c['text']+' '+c['title']).casefold()))
                score=len(terms&words)/max(1,len(terms))
                if score:scored[c['chunk_id']]=score
        if embedding and not self.vectors and self.provider and self.s.flag('ENABLE_VECTOR_SEARCH',True):self.index()
        if embedding and self.vectors and self.provider:
            q=self.provider.embed([query])[0]
            for c in self.chunks:
                v=self.vectors.get(c['chunk_id'])
                if v and len(q)==len(v):
                    cosine=sum(a*b for a,b in zip(q,v))/(max(1e-9,math.sqrt(sum(a*a for a in q)*sum(b*b for b in v))))
                    scored[c['chunk_id']]=scored.get(c['chunk_id'],0)+max(0,cosine)
        ordered=sorted(self.chunks,key=lambda c:scored.get(c['chunk_id'],0),reverse=True)
        result=[{**c,'score':scored[c['chunk_id']]} for c in ordered if c['chunk_id'] in scored][:k]
        if self.s.flag('ENABLE_GRAPH_SEARCH',True):
            ids={c['source_id'] for c in result}
            frontier=set(ids)
            for _ in range(self.s.integer('GRAPH_EXPANSION_HOPS',2)):
                frontier={e['target'] for e in self.graph_edges if e['source'] in frontier}
                ids|=frontier|{self.node_sources.get(key,key) for key in frontier}
            extra=[{**c,'score':0,'retrieval':'graph'} for c in self.chunks if c['source_id'] in ids and c['chunk_id'] not in {r['chunk_id'] for r in result}]
            result+=extra[:k]
        self.query_cache[cache_key]=result
        return result
