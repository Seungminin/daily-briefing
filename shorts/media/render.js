import os from 'node:os';
import { syncBuiltinESMExports } from 'node:module';

// HyperFrames uses availableParallelism to set the software encoder's -threads limit.
os.availableParallelism = () => 1;
syncBuiltinESMExports();
await import('./node_modules/hyperframes/dist/cli.js');
