"""Logical SQLite -> PostgreSQL checkpoint migration, preserving state and IDs.

SQLite stores complete snapshots. PostgreSQL shares a channel blob across equal
versions. Legacy snapshots can contain different mutable values for one version;
those collisions need deterministic opaque version remapping, preserving the
equality relation with versions_seen (and therefore scheduling semantics).
"""
from collections import defaultdict
from copy import deepcopy
import hashlib
from .checkpoints import open_checkpointer

def migrate_checkpoints(source_url,target_url):
    with open_checkpointer(source_url) as old,open_checkpointer(target_url) as new:
        states=list(old.list(None));values=defaultdict(set)
        def identity(state,channel,version):
            conf=state.config['configurable']
            return (conf['thread_id'],conf.get('checkpoint_ns',''),channel,str(version))
        def value_hash(value):
            kind,data=old.serde.dumps_typed(value)
            return hashlib.sha256(kind.encode()+b'\0'+data).hexdigest()
        for state in states:
            for channel,version in state.checkpoint['channel_versions'].items():
                if channel in state.checkpoint['channel_values']:
                    values[identity(state,channel,version)].add(value_hash(state.checkpoint['channel_values'][channel]))
        collisions={key for key,hashes in values.items() if len(hashes)>1}
        expected={}
        for state in reversed(states):
            checkpoint=deepcopy(state.checkpoint)
            for channel,version in list(checkpoint['channel_versions'].items()):
                if identity(state,channel,version) not in collisions:continue
                mapped=str(version).split('.',1)[0]+'.'+value_hash(checkpoint['channel_values'][channel])
                checkpoint['channel_versions'][channel]=mapped
                for seen in checkpoint['versions_seen'].values():
                    if seen.get(channel)==version:seen[channel]=mapped
            config=state.parent_config or {'configurable':{'thread_id':state.config['configurable']['thread_id'],'checkpoint_ns':state.config['configurable'].get('checkpoint_ns','')}}
            saved=new.put(config,checkpoint,state.metadata,checkpoint['channel_versions'])
            pending=defaultdict(list)
            for task,channel,value in state.pending_writes:pending[task].append((channel,value))
            for task,writes in pending.items():new.put_writes(saved,writes,task)
            expected[state.config['configurable']['checkpoint_id']]=checkpoint
        assert len(list(new.list(None)))==len(states)
        for state in states:
            loaded=new.get_tuple(state.config)
            assert loaded is not None and loaded.checkpoint==expected[state.config['configurable']['checkpoint_id']]
            assert loaded.metadata==state.metadata and loaded.parent_config==state.parent_config and loaded.pending_writes==state.pending_writes
            # Every node sees the same changed/unchanged channel relation.
            for node,seen in state.checkpoint['versions_seen'].items():
                for channel,version in state.checkpoint['channel_versions'].items():
                    assert (seen.get(channel)==version)==(loaded.checkpoint['versions_seen'][node].get(channel)==loaded.checkpoint['channel_versions'][channel])
                    previous=seen.get(channel,type(version)())
                    mapped_version=loaded.checkpoint['channel_versions'][channel]
                    mapped_previous=loaded.checkpoint['versions_seen'][node].get(channel,type(mapped_version)())
                    assert (version>previous)==(mapped_version>mapped_previous),'Channel ordering is not compatible with this migration'
        return {'checkpoint_count':len(states),'checkpoint_state_verified':True,'legacy_version_collisions_remapped':len(collisions)}
