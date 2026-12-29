## [2.5.5](https://github.com/marco0560/codira/compare/v2.5.4...v2.5.5) (2026-12-29)

### Bug Fixes

* **analyzer:** improve Python and JSON coverage ([f9f1193](https://github.com/marco0560/codira/commit/f9f1193e788ff70830599d8d5fe6639cc68fc7fe))

## [2.5.4](https://github.com/marco0560/codira/compare/v2.5.3...v2.5.4) (2026-12-10)

### Bug Fixes

* expand benchmark source coverage safely ([f2e3578](https://github.com/marco0560/codira/commit/f2e35780d7037f80c94f6aa09abcf7eaf6ca7acb))
* improve benchmark reliability and coverage diagnostics ([b9e372d](https://github.com/marco0560/codira/commit/b9e372d24e52fbe204331ba638ffe208e9fc7f01))
* strengthen benchmark reliability and provenance ([3b12154](https://github.com/marco0560/codira/commit/3b121547c4bae6049029d93fea184e3f0573e084))

## [2.5.3](https://github.com/marco0560/codira/compare/v2.5.2...v2.5.3) (2026-11-21)

### Bug Fixes

* **storage:** stream DuckDB vector writes transactionally ([eab60dc](https://github.com/marco0560/codira/commit/eab60dc59a25c92ec9b60cb50985791251a68025))

## [2.5.2](https://github.com/marco0560/codira/compare/v2.5.1...v2.5.2) (2026-11-14)

### Bug Fixes

* **indexer:** bound memory during full indexing ([693a4b4](https://github.com/marco0560/codira/commit/693a4b48cc6a174cac2319f1a791715314a994fd))

### Performance Improvements

* **storage:** index pending SQLite vectors by object ([bae6c7b](https://github.com/marco0560/codira/commit/bae6c7b8dc421c24860982a86df1ee97d1c940de))

## [2.5.1](https://github.com/marco0560/codira/compare/v2.5.0...v2.5.1) (2026-11-08)

### Bug Fixes

* **ci:** address inventory ordering and pipe timeouts ([46e501d](https://github.com/marco0560/codira/commit/46e501ddf43a6a427d4795b891c0f94197967c1d))

## [2.5.0](https://github.com/marco0560/codira/compare/v2.4.8...v2.5.0) (2026-11-08)

### Features

* **analyzer:** add optional Clang frontend comparison pilot ([078b341](https://github.com/marco0560/codira/commit/078b34168bbf4fee289118659ec883dee7bf5100))
* **analyzer:** integrate bounded C declaration macro analysis ([0e8f585](https://github.com/marco0560/codira/commit/0e8f5852d56121a21156d32fb4cf5b8cc26fb011))
* **analyzer:** integrate optional shared Clang frontend ([331e6c1](https://github.com/marco0560/codira/commit/331e6c114d11a0d9dfbd4d4e108b1649c2220c16))
* **analyzer:** integrate source-first C and C++ indexing ([8571156](https://github.com/marco0560/codira/commit/85711565921394027b7d50f385fd4a9b249a5142))
* **analyzer:** persist compiler-observed generated callables ([6a23b82](https://github.com/marco0560/codira/commit/6a23b82e044f6d74b50e6b2c8d1c70da576fda02))
* **analyzer:** prepare Clang architecture stress spike ([2050fb8](https://github.com/marco0560/codira/commit/2050fb8d83a435acf0b3fade3ec1898a0a25abee))
* **analyzer:** preserve Clang metadata and exact call identities ([43ea0fe](https://github.com/marco0560/codira/commit/43ea0fe0903a293b850c1d743120ffb9c70e3905))
* **analyzer:** preserve source-first C and C++ symbols ([99271c1](https://github.com/marco0560/codira/commit/99271c15eb05b8e78e1e20882f3fc81fbe206169))
* **analyzer:** project headers through captured owner contexts ([f5a2910](https://github.com/marco0560/codira/commit/f5a2910b514bdc70d0ef2d2df99077f953143515))
* **contracts:** persist external analysis input identity ([39fda7b](https://github.com/marco0560/codira/commit/39fda7b060974e1bf840d9fce97228a8086be550))
* **coverage:** grade bounded C documentation and enums ([7d602c4](https://github.com/marco0560/codira/commit/7d602c4cd834b4e349d56a9414f3027e39f121bf))
* **coverage:** grade bounded literal includes ([f45d643](https://github.com/marco0560/codira/commit/f45d64365fca5243e002c7238c79e8d9bab68894))
* **coverage:** grade source-owned C declarations ([702510a](https://github.com/marco0560/codira/commit/702510aa4d68acdeb4634d40858f7179c931a6b0))
* **coverage:** reconcile source call occurrences ([e525c11](https://github.com/marco0560/codira/commit/e525c11a43b7bb907ab0aac1b14603c1e04d24cf))
* **dev:** add resumable analyzer backlog evidence census ([e0dafa2](https://github.com/marco0560/codira/commit/e0dafa23c9b4f6108f9a24e11824ed75bde70c16))
* **query:** expose written C and C++ source evidence ([329fad7](https://github.com/marco0560/codira/commit/329fad728b2e90db1a4abef942f550e059fb5d31))

### Bug Fixes

* **analyzer:** admit bounded larger C++ SDK captures ([a7cf821](https://github.com/marco0560/codira/commit/a7cf82181b5385350d5141413e21bbcb3746bd58))
* **analyzer:** bind offline C++ intrinsic query observations ([1a3fc8c](https://github.com/marco0560/codira/commit/1a3fc8c1323f05fc59b387c3286776e0a5ac403e))
* **analyzer:** compose C++ annotation and namespace macro recovery ([ebf61c5](https://github.com/marco0560/codira/commit/ebf61c5e4d13c249a9df4de2a3445c1723cf4adf))
* **analyzer:** exclude primitive conversions from C++ call records ([5baf2ac](https://github.com/marco0560/codira/commit/5baf2ac4cc27761cd705c205e94d6de3d0c60487))
* **analyzer:** expand bounded C++ declaration wrappers ([a7c1011](https://github.com/marco0560/codira/commit/a7c101179dcf06098701f863d6a40ed8d8dc96c3))
* **analyzer:** expand types at their declaration position ([3c63c0a](https://github.com/marco0560/codira/commit/3c63c0abc6e5785c5690d62e095d66a6f7953c7c))
* **analyzer:** extract module and class C++ typedef aliases ([ddff8a2](https://github.com/marco0560/codira/commit/ddff8a27195beba2556af2e56ebc6e67de5d667d))
* **analyzer:** extract namespace-owned C++ friend functions ([17e71f6](https://github.com/marco0560/codira/commit/17e71f68ecd2013cc04fffa305fe403752d474b0))
* **analyzer:** extract Rust items across nested scopes ([9b30253](https://github.com/marco0560/codira/commit/9b30253df474640609a8cef323082eb19a235da3))
* **analyzer:** honor explicit C++ include search roots ([6bd56ee](https://github.com/marco0560/codira/commit/6bd56eef05a62182bc3d25ba8780c441e486a43b))
* **analyzer:** index source-proven C++ declaration macros ([6ee42c4](https://github.com/marco0560/codira/commit/6ee42c4e1c78ffc38ccfa5cdeb7bdd754b9f9d4d))
* **analyzer:** prefer complete C++ record metadata ([1008e27](https://github.com/marco0560/codira/commit/1008e27b6698fd3bacf2d9f9b2cad212063555c3))
* **analyzer:** preserve C++ linkage and record callables ([9cfd2f4](https://github.com/marco0560/codira/commit/9cfd2f4f75b9d7f106b602b1fe25e4c90d8a5b81))
* **analyzer:** preserve compiler-observed macro declarations ([f12c2eb](https://github.com/marco0560/codira/commit/f12c2eb4137685e55c8d21ca4d2a011b83947615))
* **analyzer:** preserve conditional C signatures and directive syntax ([8ceb257](https://github.com/marco0560/codira/commit/8ceb257dfe7749424636ad40ae0589c5f96a15c0))
* **analyzer:** preserve defaulted and deleted definition ranges ([be9b334](https://github.com/marco0560/codira/commit/be9b334fca9faa09886a5b43e7c8b817e5025c05))
* **analyzer:** preserve native aliases and generated prototypes ([5414a9b](https://github.com/marco0560/codira/commit/5414a9be30d15c740655412a22cd0f4082d4f3f6))
* **analyzer:** preserve native declaration identities ([95e1876](https://github.com/marco0560/codira/commit/95e18763cf2e6156290583f2443e6b1596be0b74))
* **analyzer:** preserve nested calls through forwarded type operators ([23b2440](https://github.com/marco0560/codira/commit/23b2440050111d37be5f23aabde6f9a73340f8cf))
* **analyzer:** preserve template call targets and cast operands ([86836e0](https://github.com/marco0560/codira/commit/86836e01e3b5789c574bd2aed35c1fc9d842c4be))
* **analyzer:** preserve written calls in macro arguments ([102690e](https://github.com/marco0560/codira/commit/102690e7eed8a2d514c6b3a0fa8926c03f143324))
* **analyzer:** project C macro argument statements and types ([818a47b](https://github.com/marco0560/codira/commit/818a47b5e0964d2446902a85d891d47ff43e6fd2))
* **analyzer:** project source-backed C++ assertion statements ([6654129](https://github.com/marco0560/codira/commit/665412912b31e024bd244a528136a35c6fdcc71a))
* **analyzer:** project source-evaluated C++ conditional visibility ([d9ccab4](https://github.com/marco0560/codira/commit/d9ccab42c26f38cd4bb52e9442262d004289f6cd))
* **analyzer:** project source-proven C++ statement macros ([1684471](https://github.com/marco0560/codira/commit/168447197a1a55e003496facdf36d3e8947ad523))
* **analyzer:** qualify native declaration evidence ([dc44e44](https://github.com/marco0560/codira/commit/dc44e4433047df018b93e76b4e6b3d7163041241))
* **analyzer:** recognize template headers despite incomplete macro context ([cf98d05](https://github.com/marco0560/codira/commit/cf98d050eaaacfcbf2353c0377c128a1a527c987))
* **analyzer:** recover Bash words and preserve lexical command sites ([e141cb7](https://github.com/marco0560/codira/commit/e141cb7729d735385ef772ea831543aec6965ed9))
* **analyzer:** recover C declarations from explicit header context ([bdfc777](https://github.com/marco0560/codira/commit/bdfc777de4dfac801f7ab2d34541c791a2628de7))
* **analyzer:** recover C macro parameter identities ([a3982b0](https://github.com/marco0560/codira/commit/a3982b082b658cb0c83169a893fae53656c8a859))
* **analyzer:** recover calls in constructor arguments ([fd8b796](https://github.com/marco0560/codira/commit/fd8b796a4d42357ae93475548b51750c1653da86))
* **analyzer:** recover compiler pragma operators without runtime calls ([c120186](https://github.com/marco0560/codira/commit/c12018607fa9cb812f7c8a672eb70cf57270428c))
* **analyzer:** recover complex types and preserve operator operand calls ([a838d2a](https://github.com/marco0560/codira/commit/a838d2ac069e8b79636a2d7251084e9c01e3b78c))
* **analyzer:** recover dependent constructions and exception macros ([610e738](https://github.com/marco0560/codira/commit/610e73858007a45a2b55edf43eb73765cabccb37))
* **analyzer:** recover generic TypeScript template tags ([3fd7abf](https://github.com/marco0560/codira/commit/3fd7abf575dbe7e4f533c11f66e9f453a7f70dc8))
* **analyzer:** recover guarded C API declarations ([0b06120](https://github.com/marco0560/codira/commit/0b06120bce32437b997d16288ffd5f2ab7d3828e))
* **analyzer:** recover inline and constexpr declaration macros ([bda922f](https://github.com/marco0560/codira/commit/bda922fd1c1b8fcc6478c6356aca97df59092828))
* **analyzer:** recover member operators in decltype ([7c76c9d](https://github.com/marco0560/codira/commit/7c76c9d1a3d59e17a7b1f020baf71e0d6a1655ae))
* **analyzer:** recover Python grammar gaps and original source spans ([8e04300](https://github.com/marco0560/codira/commit/8e04300a72450fe5a24aa1490bcded7e2b11adbb))
* **analyzer:** recover remaining TypeScript syntax contexts ([0a4af9f](https://github.com/marco0560/codira/commit/0a4af9fb930b7c8bbac3cf0ee29dde203e862640))
* **analyzer:** recover Rust syntax while preserving source coordinates ([df7f72a](https://github.com/marco0560/codira/commit/df7f72adf2b2a0a984e9a4e89c164a9e29223bcb))
* **analyzer:** recover source-backed C loop prefixes ([7d51ec9](https://github.com/marco0560/codira/commit/7d51ec9e7a2c3b75da5a37e33584e1444198cb28))
* **analyzer:** recover source-local C++ annotation macros ([c367d91](https://github.com/marco0560/codira/commit/c367d9113f1e87b395316fabff85b2983a9044a4))
* **analyzer:** recover source-mapped namespace macros ([f1587fe](https://github.com/marco0560/codira/commit/f1587fec9ed190d366dd13286bd2833df4a6b155))
* **analyzer:** recover written source facts and indexing failures ([a339444](https://github.com/marco0560/codira/commit/a339444d94de71e775fd82274990110f804837f4))
* **analyzer:** report bounded C macro expansion rejection honestly ([bf157c4](https://github.com/marco0560/codira/commit/bf157c4275fe4df6662a957e6608e2da9bfb16fe))
* **analyzer:** report rejected C declaration sites ([11dceda](https://github.com/marco0560/codira/commit/11dcedac3179c62ed526eaa6222fb3535e141e26))
* **analyzer:** resolve C++ initializer bindings from ordered context ([737af2a](https://github.com/marco0560/codira/commit/737af2a9f5eafc17e2ea54593110caa7c69d1b36))
* **analyzer:** retain C++ parser layout through source projection ([59d1749](https://github.com/marco0560/codira/commit/59d17498f259278d15274258b69b0f4fe058ba72))
* **analyzer:** retain guarded C++ else continuations ([533d8c8](https://github.com/marco0560/codira/commit/533d8c8fde7f1ff36837899bf2646f0133061a42))
* **analyzer:** retain nested C tags and C++ member type aliases ([08c0af6](https://github.com/marco0560/codira/commit/08c0af69943db97003b946a73ccd723c5d13fa65))
* **analyzer:** retain written calls in erased assertion arguments ([86dd319](https://github.com/marco0560/codira/commit/86dd319a3ede2d3d662cdb00b2e8473ed9d54f4a))
* **analyzer:** support Go expression allocations ([c64a406](https://github.com/marco0560/codira/commit/c64a406e1338e61f9823fc208bb686a8b1562dce))
* **backend:** Match DuckDB CSV reader dialects ([995a18c](https://github.com/marco0560/codira/commit/995a18cee908e7329ae4189b2bf52c0a57087613))
* **backend:** preserve DuckDB null values in bulk CSV writes ([39196fc](https://github.com/marco0560/codira/commit/39196fce691e677d9cebee0cceaa560654f9acbf))
* **indexer:** invalidate header-dependent C++ analysis ([1fbaf03](https://github.com/marco0560/codira/commit/1fbaf030127a4fd8cf7a284d50a9385c4da5a5f5))
* **query:** retain exact callables during context diversification ([422196a](https://github.com/marco0560/codira/commit/422196a03035a512fc9380d3ef603076f064f1ef))

### Performance Improvements

* **analyzer:** index macro lookup state per translation unit ([2b34f73](https://github.com/marco0560/codira/commit/2b34f73f902b4b68acde9169cebc48b62e043bf5))
* **analyzer:** skip proven C++ controlling guards ([df5e5dd](https://github.com/marco0560/codira/commit/df5e5dd355be45cc45ef6459afcf08c70115c3dc))
* **analyzer:** skip source-excluded C++ owner discovery ([abbddac](https://github.com/marco0560/codira/commit/abbddac4d6bc66f8cb405722d6c0a2ced41202bc))
* **config:** use native TOML reads for runtime configuration ([d781331](https://github.com/marco0560/codira/commit/d781331609a85a68f3f487ad87e492dfeeacd30a))
* **indexer:** reuse content validation for worker input checks ([7c4c2da](https://github.com/marco0560/codira/commit/7c4c2da81a1e173bf0c04312385ffb4fbabd214a))
* **scanner:** reuse relative paths during coverage scans ([e7057ad](https://github.com/marco0560/codira/commit/e7057ad8ddc2c3fefef4ad4887c9efd517de3301))

## [2.4.8](https://github.com/marco0560/codira/compare/v2.4.7...v2.4.8) (2026-10-28)

### Bug Fixes

* **analyzer:** avoid Rust coordinate reference corruption ([e58b0da](https://github.com/marco0560/codira/commit/e58b0dac2f50826108b3c2050cdf21e17a386b72))
* **dev:** honor benchmark model admission configurations ([91c4e07](https://github.com/marco0560/codira/commit/91c4e07a3c25e72ee7c3346899f92e551037bf5e))
* **dev:** moved personal-secrets ([69dc7fc](https://github.com/marco0560/codira/commit/69dc7fc48c7ec45c48b1d8664de2e8b6c7f4b2e7))

## [2.4.7](https://github.com/marco0560/codira/compare/v2.4.6...v2.4.7) (2026-10-16)

### Bug Fixes

* **analyzer:** route and traverse guarded C++ headers ([af5c5f3](https://github.com/marco0560/codira/commit/af5c5f37ab446037e20ee166d14d484dc5b30688))
* **ci:** gate git rel on publishable documentation ([41c39ef](https://github.com/marco0560/codira/commit/41c39efc4ac8c64776403a023bac6beb797a61d5))
* **cli:** allow three minutes for architecture SVG layout ([d6c1d11](https://github.com/marco0560/codira/commit/d6c1d1184b89314e11f5b40dd5ab431c3d0994a7))
* **dev:** admit actual offline model assets before benchmark workloads ([a542c86](https://github.com/marco0560/codira/commit/a542c86717046da6160f26c347505859612ab538))
* **dev:** align stress coverage cohorts across CLI and MCP ([8c9ba73](https://github.com/marco0560/codira/commit/8c9ba73e12972b545fa738e91176bbe75c815bb7))
* **dev:** explain every newly omitted conditional benchmark stage ([0853f4f](https://github.com/marco0560/codira/commit/0853f4f0e33bfa3e0d94f5cd351f4bcd70c36620))
* **dev:** explain partial benchmark outcomes with timestamps ([8e54c8b](https://github.com/marco0560/codira/commit/8e54c8b97454d75861c2c86719dcdbabdf7fcd84))
* **dev:** integrate stress corrections and align validation contracts ([3c1a45c](https://github.com/marco0560/codira/commit/3c1a45c3f50d127211196aa95e0a6408f722dfe4))
* **dev:** preserve isolated benchmark profiling controls and evidence ([9de487f](https://github.com/marco0560/codira/commit/9de487fd37a059884aedf61f97d4521e26b01c09))
* **dev:** propagate SVG budgets and retain render outcomes ([0185392](https://github.com/marco0560/codira/commit/018539263245706b978381628eb1eccf71ba1850))
* **dev:** record native SIMD and retain MCP diagnostics ([804aa6e](https://github.com/marco0560/codira/commit/804aa6e09600648e64ae0427754ee5980f717e15))
* **dev:** resolve final stress benchmark failures ([d887c2e](https://github.com/marco0560/codira/commit/d887c2e57d7f8d63fd6c4a6dbba14df0edce562c))
* **dev:** timestamp benchmark progress outcomes ([eee8bef](https://github.com/marco0560/codira/commit/eee8bef626c70363b0964a2ed89defe6a1bca755))
* **embeddings:** checkpoint pending batches and repair recovery ([495dc44](https://github.com/marco0560/codira/commit/495dc4433403803ac8ff47ca022c3bab45cd7094))
* **embeddings:** resolve cached models and preserve offline policy ([9ef0809](https://github.com/marco0560/codira/commit/9ef0809d6a9189440c936a556ea6ae6d4bc1d8da))
* **query:** preserve canonical method graph identities ([210eadc](https://github.com/marco0560/codira/commit/210eadc3e6b544ebc98a1153ba2b20ea8075377c))

### Performance Improvements

* **backend:** bound DuckDB inventory aggregation and expose budgets ([dd7bc43](https://github.com/marco0560/codira/commit/dd7bc437f1bafb34df7f6e186162452361b5d8cf))

## [2.4.6](https://github.com/marco0560/codira/compare/v2.4.5...v2.4.6) (2026-10-11)

### Bug Fixes

* **backend:** specify DuckDB bulk CSV dialect ([4a17117](https://github.com/marco0560/codira/commit/4a17117a8a91f2d48a013a27864db49630be339f))
* **cli:** allow one minute for architecture SVG layout ([e57cb48](https://github.com/marco0560/codira/commit/e57cb48e18164e77e48c7b23cf62db0757fa041f))
* **dev:** show remaining benchmark stage counts ([e385ef3](https://github.com/marco0560/codira/commit/e385ef392030b053f21061849c4afa3538a81e73))

### Performance Improvements

* **query:** resolve architecture imports by prefix lookup ([340d069](https://github.com/marco0560/codira/commit/340d0692900b5ef02c9d8f3bc4fe2525249bb57d))

## [2.4.5](https://github.com/marco0560/codira/compare/v2.4.4...v2.4.5) (2026-10-11)

### Bug Fixes

* **ci:** restore reliable NumPy documentation audits ([0484fd1](https://github.com/marco0560/codira/commit/0484fd14c1cf0d83dd17f46e1f023b3349af5eea))

## [2.4.4](https://github.com/marco0560/codira/compare/v2.4.3...v2.4.4) (2026-10-11)

### Bug Fixes

* **analyzer:** normalize deep Python syntax and finalize failures ([2f6a3e3](https://github.com/marco0560/codira/commit/2f6a3e3fde383f7a62e136dfc3d3dded97748da8))
* **analyzer:** preserve Go package declaration scope and names ([3c14745](https://github.com/marco0560/codira/commit/3c147458c4f9efc81ff4911315f14aa38b4cb5d4))
* **process:** isolate benchmark registries by backend profile ([b0a3433](https://github.com/marco0560/codira/commit/b0a34333affa5f7c33f7652ca6c290766f7a557b))
* **process:** retain command errors and independent RSS evidence ([f2c4033](https://github.com/marco0560/codira/commit/f2c403334f21478e49c93c22649cf9f38a1d4d28))

### Performance Improvements

* **backend:** batch architecture reads and bound SVG layout ([8063b48](https://github.com/marco0560/codira/commit/8063b48b28d1bb62648cdd8389ad2e26928e1e3b))
* **query:** batch source-anchor enclosing range resolution ([3efb109](https://github.com/marco0560/codira/commit/3efb109b6d34b941ce77dcf2058e81cb4ce495c7))

## [2.4.3](https://github.com/marco0560/codira/compare/v2.4.2...v2.4.3) (2026-10-11)

### Bug Fixes

* **process:** separate coverage gaps from failed source retries ([c3f9598](https://github.com/marco0560/codira/commit/c3f959853f59b2cc167209c13625034d5dd66da9))

## [2.4.2](https://github.com/marco0560/codira/compare/v2.4.1...v2.4.2) (2026-10-10)

### Bug Fixes

* **analyzer:** distinguish Go initialization declarations ([7c4e7cf](https://github.com/marco0560/codira/commit/7c4e7cf5ced54e851bd98097fded7a9c59fdfd88))
* **analyzer:** distinguish TypeScript accessor and static members ([b0f9273](https://github.com/marco0560/codira/commit/b0f9273dd83e3058962f4f92e0dd882a21fdfa78))
* **analyzer:** preserve distinct Rust source declarations ([fc80fb3](https://github.com/marco0560/codira/commit/fc80fb3d3a18f7d68522502225d52c206a6a38e7))
* **indexer:** keep usable partial indexes queryable ([d191fda](https://github.com/marco0560/codira/commit/d191fda2bb9d16ca52ade6f512e7682de774a72a))
* **process:** benchmark usable partial indexes transparently ([c8a0ee3](https://github.com/marco0560/codira/commit/c8a0ee3fd5a0e68c777f2e4cf1cc7ebf992c529a))

## [2.4.1](https://github.com/marco0560/codira/compare/v2.4.0...v2.4.1) (2026-10-10)

### Bug Fixes

* **ci:** bind uv workflows to Python 3.13 ([a879e0d](https://github.com/marco0560/codira/commit/a879e0df824141232c5058909f9fa0f1a9758d40)), closes [#15](https://github.com/marco0560/codira/issues/15)

## [2.4.0](https://github.com/marco0560/codira/compare/v2.3.0...v2.4.0) (2026-10-09)

### Features

* **query:** federate local repository families ([0fff3d2](https://github.com/marco0560/codira/commit/0fff3d2b6a996afeef3dad271f59542862607cf5)), closes [#15](https://github.com/marco0560/codira/issues/15)

## [2.3.0](https://github.com/marco0560/codira/compare/v2.2.1...v2.3.0) (2026-10-09)

### Features

* **dev:** deliver automatic embedding retrieval quality benchmark ([908dbbf](https://github.com/marco0560/codira/commit/908dbbff041ff84c8412e13c04a58f8c4699c561)), closes [#59](https://github.com/marco0560/codira/issues/59)

## [2.2.1](https://github.com/marco0560/codira/compare/v2.2.0...v2.2.1) (2026-10-08)

### Bug Fixes

* **dev:** add deterministic workflow preflights ([6e0dbe1](https://github.com/marco0560/codira/commit/6e0dbe1d51895d56fc7c8c1b9c667105654f27b1))

## [2.2.0](https://github.com/marco0560/codira/compare/v2.1.0...v2.2.0) (2026-10-08)

### Features

* **dev:** preserve image rebuild recipes by default ([e928379](https://github.com/marco0560/codira/commit/e9283792d82a3e47834aedccf15cc4657052b27a))

### Bug Fixes

* **ci:** fetch frozen benchmark revisions before validation ([c697a36](https://github.com/marco0560/codira/commit/c697a36e762b7d28d9b18e3d5fc7832cc2640859))

## [2.1.0](https://github.com/marco0560/codira/compare/v2.0.2...v2.1.0) (2026-10-07)

### Features

* **dev:** deliver the agent efficiency benchmark suite ([26a74b6](https://github.com/marco0560/codira/commit/26a74b69cc119a19a3d9f41a4453fd814f3a0b3d)), closes [#53](https://github.com/marco0560/codira/issues/53) [#53](https://github.com/marco0560/codira/issues/53) [#53](https://github.com/marco0560/codira/issues/53)

## [2.0.2](https://github.com/marco0560/codira/compare/v2.0.1...v2.0.2) (2026-09-05)

### Bug Fixes

* **analyzer:** disambiguate JavaScript callables ([1839a2a](https://github.com/marco0560/codira/commit/1839a2a267671982e53979eb626f1c0256aca679))
* **analyzer:** disambiguate TypeScript overloads ([db573e2](https://github.com/marco0560/codira/commit/db573e2832578acc7ea25baeefd60c20b5325bca))
* **analyzer:** report parser recovery ([3d1e37e](https://github.com/marco0560/codira/commit/3d1e37edd9eaf27e423915f055b80b87a695b4db))
* **backend:** clear deleted deferred documentation ([9b267f9](https://github.com/marco0560/codira/commit/9b267f9113a6b6c5bfde12fee162923edca1fa30))
* **backend:** make DuckDB full rebuild index DDL atomic ([b4ee96d](https://github.com/marco0560/codira/commit/b4ee96da449023b2fc3e5db250d0123ad33ca6bd))
* **backend:** order bounded module symbols ([b55bce7](https://github.com/marco0560/codira/commit/b55bce770e6c299db80d23a96dc430d55943e9bf))
* **config:** support recursive route globs ([22ab28c](https://github.com/marco0560/codira/commit/22ab28c07b392a2bdea9d0933089f62f07227f05))
* **contracts:** expose MCP search profiles ([86eac70](https://github.com/marco0560/codira/commit/86eac7090eae2eae38b8d927d11f5b738cb5f891))
* **coverage:** reject incomplete benchmark inputs ([5ee92da](https://github.com/marco0560/codira/commit/5ee92dab81a3ac1aacf5af25c94b4b3ceb5618df))
* **docs:** accept normalized Doxygen text ([3ef680c](https://github.com/marco0560/codira/commit/3ef680c13e0aaf0e664f032a81cac7dd30496ab2))
* **embeddings:** constrain download manifests ([e93031a](https://github.com/marco0560/codira/commit/e93031a664d89c05983d2595c9a18f98aa2ee818))
* **embeddings:** delegate persistent reset to plugins ([25ea2d0](https://github.com/marco0560/codira/commit/25ea2d06dacb7ac612f839bee5720f73b90d9c40))
* **embeddings:** route calibration through active engine ([f40163e](https://github.com/marco0560/codira/commit/f40163ee0bc25ea665e526e8c0ccec5334ea5e67))
* **indexer:** block failed full-index publication ([ea41454](https://github.com/marco0560/codira/commit/ea41454fbbc20425c2d3091b2ab0a996057b0e65))
* **indexer:** expose partial generation warnings ([69208df](https://github.com/marco0560/codira/commit/69208df99c1ad105ed25cb9bd4a345eeed2c00bb))
* **indexer:** mark partial ready generations ([da3ae7f](https://github.com/marco0560/codira/commit/da3ae7f4458efbfc2b577b766adb5c2a1b11cf56))
* **indexer:** recover from daemon status failures ([81d44f0](https://github.com/marco0560/codira/commit/81d44f005220f862d583b175230503438b8a7e18))
* **package:** declare demo backend dependency ([a465ea0](https://github.com/marco0560/codira/commit/a465ea057963f78ac8b06329f5c2671e13973005))
* **package:** expose installer lifecycle receipts ([aa749d4](https://github.com/marco0560/codira/commit/aa749d4a9405c26da31fa876918905de4868d216))
* **package:** install managed launcher module ([42c395f](https://github.com/marco0560/codira/commit/42c395ff783f3a9263a9a0adbd2d5a548881132a))
* **package:** route target environments ([beef8c1](https://github.com/marco0560/codira/commit/beef8c1c81a15691046bc98a7d63be5918905b8a))
* **package:** validate installer plans against schema ([5c33e93](https://github.com/marco0560/codira/commit/5c33e93f83a476da804f664cda72711f938189b3))
* **process:** preserve validation failure ([2bdbff2](https://github.com/marco0560/codira/commit/2bdbff2dfa832aafaed08f53a0c9fb567163c6cc))
* **process:** type-check first-party package tests ([b4b96b9](https://github.com/marco0560/codira/commit/b4b96b9aa8f6e9e8060605ef6d07cd07e0c5c0ad))
* **query:** bound daemon shutdown operations ([6d384e5](https://github.com/marco0560/codira/commit/6d384e52ee3d045a436a26d08b1efdefe792728f))
* **query:** keep daemon refreshes monotonic ([906f6e4](https://github.com/marco0560/codira/commit/906f6e4465fa52bb03663fd592e4c597657af1be))
* **registry:** hint missing language analyzers ([6cff856](https://github.com/marco0560/codira/commit/6cff856937eafd1d9af6551aab1b5cf7ea5f9c35))
* **registry:** route documentation audit providers ([1e2ba18](https://github.com/marco0560/codira/commit/1e2ba1894ae71e1f41169b87d8b96c115517a384))
* **scanner:** cap source ingestion size ([a051086](https://github.com/marco0560/codira/commit/a0510867f1d90e03afb718aaf35ddfd2e5c89fb4))
* **scanner:** reject escaped source links ([5be273b](https://github.com/marco0560/codira/commit/5be273bd3ac3c1a5e9133fa25790eec26766e1ae))
* **semantic:** retain switched Qdrant ownership ([5625edf](https://github.com/marco0560/codira/commit/5625edf35245278136b89c227c8ed3bdc0a4653f))
* **storage:** snapshot SQLite vectors atomically ([6bdd5c9](https://github.com/marco0560/codira/commit/6bdd5c919c44d9c3f240d8b3ac640c824a7a581f))

### Performance Improvements

* **query:** batch reference enrichment ([5d93a20](https://github.com/marco0560/codira/commit/5d93a20c555ce9e7a483b34b5ddff93740c005a9))

## [2.0.1](https://github.com/marco0560/codira/compare/v2.0.0...v2.0.1) (2026-09-03)

### Bug Fixes

* **release:** configure notes preset ([d8a4b05](https://github.com/marco0560/codira/commit/d8a4b055e058f6ea6fb1aa149590998273315d88))
* **release:** update GitHub release plugin ([5f2f860](https://github.com/marco0560/codira/commit/5f2f860430e01bf8b02a0cb449c1830f436684fd))

# [2.0.0](https://github.com/marco0560/codira/compare/v1.67.1...v2.0.0) (2026-08-25)


* feat(semantic)!: add pluggable similarity-index retrieval ([b289ced](https://github.com/marco0560/codira/commit/b289ceda3f9ea5560a077016959d88a55cba36df)), closes [#20](https://github.com/marco0560/codira/issues/20)
* feat(plugins)!: add authenticated Qdrant similarity index ([a67c6a8](https://github.com/marco0560/codira/commit/a67c6a8a78d4125c37728c1e5ba9f92142f83f23)), closes [#71](https://github.com/marco0560/codira/issues/71)


### BREAKING CHANGES

* Configuration schema version 2 replaces the prior semantic retrieval configuration.
* Existing similarity-related persisted artifacts must be reset and rebuilt by reindexing.
* Vector stores no longer own semantic retrieval implementation or approximate-index configuration.
* No staged deprecation, automatic migration, or legacy configuration compatibility is provided.
* Similarity search now returns typed result envelopes with credential-free
  provenance. First-party distributions must resolve matching `2.x` core and
  plugin wheels; Qdrant is a strict server-mode, official-bundle dependency.

## [1.67.1](https://github.com/marco0560/codira/compare/v1.67.0...v1.67.1) (2026-08-23)


### Bug Fixes

* **docs:** fixed docstring for missing parameters ([d5893be](https://github.com/marco0560/codira/commit/d5893be71af0c183e6150fba9d88487e7f3541a6))

# [1.67.0](https://github.com/marco0560/codira/compare/v1.66.0...v1.67.0) (2026-08-23)


### Features

* **analyzer:** add Go and doc-comment plugins ([f497b9f](https://github.com/marco0560/codira/commit/f497b9ffd2526dd91319d9cb583f2909f29753e1)), closes [#38](https://github.com/marco0560/codira/issues/38) [#38](https://github.com/marco0560/codira/issues/38)

# [1.66.0](https://github.com/marco0560/codira/compare/v1.65.0...v1.66.0) (2026-08-23)


### Features

* **analyzer:** add TypeScript and TSDoc plugins ([6b76431](https://github.com/marco0560/codira/commit/6b76431b26f30909d2b6c8b659cfce2c457f9040)), closes [#37](https://github.com/marco0560/codira/issues/37) [#37](https://github.com/marco0560/codira/issues/37)

# [1.65.0](https://github.com/marco0560/codira/compare/v1.64.0...v1.65.0) (2026-08-23)


### Features

* **analyzer:** add JavaScript and JSDoc plugins ([d36a6c2](https://github.com/marco0560/codira/commit/d36a6c216884659cb5ea0f20ccc72a7b83cbfe74)), closes [#36](https://github.com/marco0560/codira/issues/36) [#36](https://github.com/marco0560/codira/issues/36)

# [1.64.0](https://github.com/marco0560/codira/compare/v1.63.1...v1.64.0) (2026-08-23)


### Features

* **analyzer:** add Rust analysis and documentation audit ([7337803](https://github.com/marco0560/codira/commit/7337803c6853df140214fa8099a20f5479a1001d)), closes [#40](https://github.com/marco0560/codira/issues/40)

## [1.63.1](https://github.com/marco0560/codira/compare/v1.63.0...v1.63.1) (2026-08-22)


### Bug Fixes

* **hooks:** run package tests before push ([6f5e0f9](https://github.com/marco0560/codira/commit/6f5e0f9f81ab741354551f384eb4ff8ae50fed64))

# [1.63.0](https://github.com/marco0560/codira/compare/v1.62.2...v1.63.0) (2026-08-22)


### Features

* add architecture reports and read-only MCP retrieval ([107f522](https://github.com/marco0560/codira/commit/107f522c20cc6ba80ea71a2df60c5f7562a7add2)), closes [#54](https://github.com/marco0560/codira/issues/54) [#70](https://github.com/marco0560/codira/issues/70)

## [1.62.2](https://github.com/marco0560/codira/compare/v1.62.1...v1.62.2) (2026-08-17)


### Bug Fixes

* **analyzer:** avoid false target-version diagnostics in python analyzer ([c146c7e](https://github.com/marco0560/codira/commit/c146c7e6247d5a40415d197fe427a0d22ccaa68e))

## [1.62.1](https://github.com/marco0560/codira/compare/v1.62.0...v1.62.1) (2026-08-17)


### Bug Fixes

* harden tooling compatibility ([5eaee3e](https://github.com/marco0560/codira/commit/5eaee3eb6f30a520280081eb10a07a6aaf239a6a))

# [1.62.0](https://github.com/marco0560/codira/compare/v1.61.0...v1.62.0) (2026-08-15)


### Features

* **contracts:** decouple host runtime from target repositories ([902f711](https://github.com/marco0560/codira/commit/902f7118c9043b7b991025cb4b6def5c8cb634b2))

# [1.61.0](https://github.com/marco0560/codira/compare/v1.60.0...v1.61.0) (2026-08-10)


### Features

* **package:** add standalone Codira installer ([317bb08](https://github.com/marco0560/codira/commit/317bb087bc785c189355755103b066b1f3ae21e5))

# Unreleased

### Features

* **installer:** add the standalone Textual setup workflow, offline release
  rehearsal, and cross-platform installer smoke coverage

# [1.60.0](https://github.com/marco0560/codira/compare/v1.59.0...v1.60.0) (2026-08-08)


### Features

* **cli:** add optional automatic indexing daemon ([1c7f87e](https://github.com/marco0560/codira/commit/1c7f87e6243a76f372f76eb086bddbeaf89d6c6b)), closes [#22](https://github.com/marco0560/codira/issues/22)
* **query:** add repository-local warm query daemon ([bc162ee](https://github.com/marco0560/codira/commit/bc162eeb747539b2d2532b92c4c69d87f0030733)), closes [#22](https://github.com/marco0560/codira/issues/22)

# [1.59.0](https://github.com/marco0560/codira/compare/v1.58.0...v1.59.0) (2026-08-04)


### Features

* **contracts:** expose MCP capability discovery ([1ffa67b](https://github.com/marco0560/codira/commit/1ffa67b1c2d556585bd389c76e8e078190a8ae04))

# [1.58.0](https://github.com/marco0560/codira/compare/v1.57.0...v1.58.0) (2026-08-04)


### Features

* **contracts:** ship local MCP interface ([ffaf852](https://github.com/marco0560/codira/commit/ffaf8523cf2d707c2a1f7c68c5c0f2687ce7cb9a)), closes [#22](https://github.com/marco0560/codira/issues/22) [#58](https://github.com/marco0560/codira/issues/58) [#63](https://github.com/marco0560/codira/issues/63) [#64](https://github.com/marco0560/codira/issues/64) [#65](https://github.com/marco0560/codira/issues/65) [#66](https://github.com/marco0560/codira/issues/66) [#51](https://github.com/marco0560/codira/issues/51)

# [1.57.0](https://github.com/marco0560/codira/compare/v1.56.0...v1.57.0) (2026-08-02)


### Features

* **contracts:** define MCP interface ([7a93d51](https://github.com/marco0560/codira/commit/7a93d519c09f377c23ecb99925dd0264ccc5985e)), closes [#62](https://github.com/marco0560/codira/issues/62)

# [1.56.0](https://github.com/marco0560/codira/compare/v1.55.0...v1.56.0) (2026-07-26)


### Features

* **coverage:** add configurable suffix exclusions ([bc7e95c](https://github.com/marco0560/codira/commit/bc7e95ca748817e188b787403bbca8988247de74))

# [1.55.0](https://github.com/marco0560/codira/compare/v1.54.0...v1.55.0) (2026-07-24)


### Bug Fixes

* **cli:** group version plugin families ([75e17bc](https://github.com/marco0560/codira/commit/75e17bc175398ab8188164f1365cdae79d6a9c54))


### Features

* **plugins:** expose documentation audit capability routing ([9bcc02e](https://github.com/marco0560/codira/commit/9bcc02e688cf4b227053e81177f418a5feb38aba))

# [1.54.0](https://github.com/marco0560/codira/compare/v1.53.0...v1.54.0) (2026-07-24)


### Features

* **plugins:** add documentation audit conventions ([b19602c](https://github.com/marco0560/codira/commit/b19602cd600be104c54727477ec4c6fdba252774)), closes [#4](https://github.com/marco0560/codira/issues/4) [#4](https://github.com/marco0560/codira/issues/4)

# [1.53.0](https://github.com/marco0560/codira/compare/v1.52.0...v1.53.0) (2026-07-22)


### Features

* **coverage:** configure analyzer-aware coverage roots ([92e8325](https://github.com/marco0560/codira/commit/92e8325bef577ddd54643bab4f45cd98cd136bd3)), closes [#6](https://github.com/marco0560/codira/issues/6)

# [1.52.0](https://github.com/marco0560/codira/compare/v1.51.0...v1.52.0) (2026-07-22)


### Features

* **indexer:** add safe concurrent analyzer scheduling ([73a9184](https://github.com/marco0560/codira/commit/73a918479e671b4e899d921788a3bdc466429fe2)), closes [#55](https://github.com/marco0560/codira/issues/55)

# [1.51.0](https://github.com/marco0560/codira/compare/v1.50.0...v1.51.0) (2026-07-21)


### Bug Fixes

* **embeddings:** batch vector cache lookups ([97862d0](https://github.com/marco0560/codira/commit/97862d0c15aeaee2dbfe0fb37fd4aa4c67907fba))
* **embeddings:** bound sqlite vector retrieval ([195454c](https://github.com/marco0560/codira/commit/195454c4f9371bee6e73f0656a1dfbe00c49464d))


### Features

* **embeddings:** merge vector-store authority branch ([8312c38](https://github.com/marco0560/codira/commit/8312c38b017534a8aaa65b5e3d51bcc70aea646c))

# [1.50.0](https://github.com/marco0560/codira/compare/v1.49.0...v1.50.0) (2026-07-20)


### Features

* **dev:** added Context7 MCP server for up-to-date documentation ([9783519](https://github.com/marco0560/codira/commit/9783519c42d43dc3e1f1e0f66e76d9e2c079b10c))

# [1.49.0](https://github.com/marco0560/codira/compare/v1.48.1...v1.49.0) (2026-07-16)


### Bug Fixes

* **dev:** repair retrieval quality scoring ([037a784](https://github.com/marco0560/codira/commit/037a78422fc584e3fda7a581ff3f285661e2e480))


### Features

* **indexer:** refresh dirty tracked files ([950103d](https://github.com/marco0560/codira/commit/950103d5e65d835ecab26d24873fc49ad8e35db7))

## [1.48.1](https://github.com/marco0560/codira/compare/v1.48.0...v1.48.1) (2026-07-11)


### Performance Improvements

* **embeddings:** tune local ONNX quality baseline ([9856913](https://github.com/marco0560/codira/commit/9856913434a0541f6d9a774bc32f31f11c2c5b42))

# [1.48.0](https://github.com/marco0560/codira/compare/v1.47.2...v1.48.0) (2026-07-07)


### Features

* **embeddings:** add retrieval quality benchmark tooling ([84b1435](https://github.com/marco0560/codira/commit/84b1435f4f7dd384d14d8656a7b65e2febcea2ec))

## [1.47.2](https://github.com/marco0560/codira/compare/v1.47.1...v1.47.2) (2026-07-04)


### Bug Fixes

* **embeddings:** bound indexing work payloads ([5186ff9](https://github.com/marco0560/codira/commit/5186ff9357ba155ab76421dd48f7afd0b8da2b58))

## [1.47.1](https://github.com/marco0560/codira/compare/v1.47.0...v1.47.1) (2026-07-04)


### Bug Fixes

* **process:** continue split experiments after gate failures ([5278b0c](https://github.com/marco0560/codira/commit/5278b0c0d2a73ad2c7072dedc72fc2e4681aa5c7))
* **process:** harden embedding campaign resume ([f3af5a4](https://github.com/marco0560/codira/commit/f3af5a4e2445ae7f13081068f05326c899912730))
* **process:** reuse adaptive indexes in benchmarks ([863f1dc](https://github.com/marco0560/codira/commit/863f1dcca4090bfebc170e4a4a6130ac7e124d5c))

# [1.47.0](https://github.com/marco0560/codira/compare/v1.46.0...v1.47.0) (2026-06-30)


### Features

* **embeddings:** add vector store purge command ([7807f83](https://github.com/marco0560/codira/commit/7807f83adbfb4e5b8d8d861c6ed77a9eb28d7b96))

# [1.46.0](https://github.com/marco0560/codira/compare/v1.45.0...v1.46.0) (2026-06-30)


### Bug Fixes

* **config:** expose embedding plugin configuration ([20dfd1c](https://github.com/marco0560/codira/commit/20dfd1c602c8737d46b2fe12e201fdca4f83b9b6))


### Features

* **config:** isolate repo config overrides ([23e37bc](https://github.com/marco0560/codira/commit/23e37bc67759a131b6d0aa3e9cfcb3c5392873de))

# [1.45.0](https://github.com/marco0560/codira/compare/v1.44.6...v1.45.0) (2026-06-30)


### Bug Fixes

* **backend:** DuckDB full-index embedding flushes now reuse cached vectors ([cc0f7b2](https://github.com/marco0560/codira/commit/cc0f7b2f9e3bd7d3bad5b0c5e942282de27dc452))
* **dev:** align validation import allowlists ([72a87e6](https://github.com/marco0560/codira/commit/72a87e60b1d45bf9abe9c12da6a348e64b577b74))
* **dev:** corrected script in config files generation and user interface ([f40e324](https://github.com/marco0560/codira/commit/f40e324ee0aeb316b6e63409455d78e4b3e4726d))
* **dev:** keep uv codira plugins installed ([b05c183](https://github.com/marco0560/codira/commit/b05c1835de12dd795863f30fd9f6d7b194f36885))
* **dev:** support direct script help and clean audit ([50ce778](https://github.com/marco0560/codira/commit/50ce7784cb636c540aa7af1a2e515d865eb56a0c))
* **embeddings:** batch DuckDB vector-store writes ([c11c0ff](https://github.com/marco0560/codira/commit/c11c0ff13cab5a381df4e642cde8b485b593f79d))
* **embeddings:** bound ONNX embedding batches and truncate long inputs ([9d55e0e](https://github.com/marco0560/codira/commit/9d55e0ed1414434caffb64689466e363879d7a2a))
* **embeddings:** harden plugin schemas and duckdb connections ([af02c1d](https://github.com/marco0560/codira/commit/af02c1df3527562bcbbb4806b4a16196dc3d76b1))
* **embeddings:** honor output dir for vector stores ([4cad5d9](https://github.com/marco0560/codira/commit/4cad5d9c536e43a50edcd4be78c91580b771c6a6))
* **embeddings:** make model campaign preflight executable ([ae3c2a2](https://github.com/marco0560/codira/commit/ae3c2a21130419744581429d7b31aac6a96f9041))
* **hooks:** call python release audit in pre-push ([7b7feb3](https://github.com/marco0560/codira/commit/7b7feb3eb3f627ad50e565e920da516c925a86d4))


### Features

* **config:** select embedding vector plugins ([e285536](https://github.com/marco0560/codira/commit/e285536daffe69eb5453ede03a694c6b08f2a034))
* **contracts:** add embedding vector plugin contracts ([54d076e](https://github.com/marco0560/codira/commit/54d076e2fff7d9758cdbb5546bbd6ea15854e14e))
* **embeddings:** add local vector store packages ([a22d2c3](https://github.com/marco0560/codira/commit/a22d2c3487d39eaaf59a4937aa129b877d9cbfde))
* **embeddings:** add matrix plan harness ([7f698b4](https://github.com/marco0560/codira/commit/7f698b469c0618125d5a499efa30a17192bf38f2))
* **embeddings:** add model manifest tooling ([6fa3c65](https://github.com/marco0560/codira/commit/6fa3c650a1481cd9c0aa8f8f255577530e1e6e38))
* **embeddings:** add onnx engine package ([7aa7456](https://github.com/marco0560/codira/commit/7aa7456a646474358fc27d1ca66a7eb8ed46dcc2))
* **embeddings:** add sentence transformers engine package ([894d82a](https://github.com/marco0560/codira/commit/894d82a8a0039cd30e18011501cd17c42c9c9792))
* **embeddings:** add split engine experiments ([20dcd14](https://github.com/marco0560/codira/commit/20dcd1405085c6ce79d41597034bd2b8c5214fef))
* **embeddings:** add vector store row APIs ([ed2637e](https://github.com/marco0560/codira/commit/ed2637e8f61f68a54dabb10e6216c3403a068283))
* **embeddings:** clear drained vector pending rows ([9ef50de](https://github.com/marco0560/codira/commit/9ef50de916f4dd003f72eae1473ce9c63cf90261))
* **embeddings:** initialize vector store lifecycle ([5ae75aa](https://github.com/marco0560/codira/commit/5ae75aa037d3c0c34677006144c131436a02fe57))
* **embeddings:** merge embedding plugin branch ([1506e3d](https://github.com/marco0560/codira/commit/1506e3d8b928699db5cb59def1413aa7aab532dd))
* **embeddings:** mirror deferred vectors to vector store ([f8ac470](https://github.com/marco0560/codira/commit/f8ac4704a1407bbb924acf49913f809fe11f98ea))
* **embeddings:** persist materialized vectors in stores ([c7051fc](https://github.com/marco0560/codira/commit/c7051fcabb5843e7e85593425cd4e8ee200e0698))
* **embeddings:** read similarity from vector stores ([175a26c](https://github.com/marco0560/codira/commit/175a26ce0269c0b8c49472c5db30e817f2879d31))
* **plugins:** report embedding families in caps ([98c6089](https://github.com/marco0560/codira/commit/98c6089f61969e90be6ce2acfdb63e1300bb1917))


### Performance Improvements

* **backend:** add duckdb full-index bulk path ([57e012f](https://github.com/marco0560/codira/commit/57e012ffe696f45850c009f71c4da128c39f027f))
* **backend:** add duckdb write profiling ([e841a90](https://github.com/marco0560/codira/commit/e841a904208d7b7523dffe2d3ff2bde92fc3d0d0))
* **backend:** move schema ownership to plugins ([1be3c18](https://github.com/marco0560/codira/commit/1be3c189785d7e91d9b14b92cb89564453e0255a))
* **backend:** preserve DuckDB full-index vectors ([d4ec086](https://github.com/marco0560/codira/commit/d4ec086b33dc532007232a0692c48d83b779f412))
* **backend:** reduce duckdb full-index lifecycle cost ([7b62216](https://github.com/marco0560/codira/commit/7b6221630a6d01ba63a2b5bea2d53c9301f69d44))
* **backend:** reduce duckdb full-index planning cost ([1982c1a](https://github.com/marco0560/codira/commit/1982c1ae4e7292d07cc5e8a9ea3bbc8b9bb85f01))
* **config:** cache effective config per command ([d2eab3b](https://github.com/marco0560/codira/commit/d2eab3b9a43572f2ffab6b211418aebdacaf0a1a))
* **embeddings:** cache duckdb vector set ids ([ca40a55](https://github.com/marco0560/codira/commit/ca40a55414a94d51228df210ff60e03a5b380a78))
* **registry:** cache active plugins per command ([bb0404b](https://github.com/marco0560/codira/commit/bb0404b9c0729a8cd1d7b4a1a59dc06905db364c))

## [1.44.6](https://github.com/marco0560/codira/compare/v1.44.5...v1.44.6) (2026-06-18)


### Bug Fixes

* **backend:** honor repo backend config ([8d66b3c](https://github.com/marco0560/codira/commit/8d66b3c55936d876490469a02d47898b13e58412))

## [1.44.5](https://github.com/marco0560/codira/compare/v1.44.4...v1.44.5) (2026-06-18)


### Bug Fixes

* **backend:** bound DuckDB deferred embedding writes ([530e80f](https://github.com/marco0560/codira/commit/530e80f885521a7aaea1d80b6224b6269b25d13e))

## [1.44.4](https://github.com/marco0560/codira/compare/v1.44.3...v1.44.4) (2026-06-13)


### Bug Fixes

* **backend:** implement DuckDB warm full-reindex fix ([3cbce4a](https://github.com/marco0560/codira/commit/3cbce4a22075edbec86dd4e4362e00b4eee9304e))

## [1.44.3](https://github.com/marco0560/codira/compare/v1.44.2...v1.44.3) (2026-06-12)


### Performance Improvements

* **backend:** fix repeated full index regression for DuckDB backend ([dbbd471](https://github.com/marco0560/codira/commit/dbbd47149b59e552ac3a3a67a68dd0284fe08891))

## [1.44.2](https://github.com/marco0560/codira/compare/v1.44.1...v1.44.2) (2026-06-11)


### Bug Fixes

* **backend:** batch duckdb embedding cache writes ([a5107c6](https://github.com/marco0560/codira/commit/a5107c62ad142e2b201578f3a534090a824a829f)), closes [#57](https://github.com/marco0560/codira/issues/57) [#57](https://github.com/marco0560/codira/issues/57)

## [1.44.1](https://github.com/marco0560/codira/compare/v1.44.0...v1.44.1) (2026-06-07)


### Bug Fixes

* **dev:** corrected benchmark script ([35fa38a](https://github.com/marco0560/codira/commit/35fa38a0aa81edf4b4d8776d38cc9b16788aee7e))

# [1.44.0](https://github.com/marco0560/codira/compare/v1.43.2...v1.44.0) (2026-06-07)


### Bug Fixes

* **dev:** repair benchmark hyperfine invocation ([6e81655](https://github.com/marco0560/codira/commit/6e81655160d26fcff3bed05c5c829ed426d29d09)), closes [#57](https://github.com/marco0560/codira/issues/57)


### Features

* Add comprehensive embedding-performance roadmap and optimization plan ([efdb5c9](https://github.com/marco0560/codira/commit/efdb5c94d2345cfd1357ecf92396877f9d3c24eb))
* **config:** add embedding indexing contract ([7eab86c](https://github.com/marco0560/codira/commit/7eab86c1e1ca8e16a35fd79506711aa1513e1e87)), closes [#57](https://github.com/marco0560/codira/issues/57)
* **embeddings:** apply volume controls ([c4c63d8](https://github.com/marco0560/codira/commit/c4c63d8b3e6d3bba4b528086b21ab27defaec1d0)), closes [#57](https://github.com/marco0560/codira/issues/57)
* **embeddings:** support deferred indexing ([d669853](https://github.com/marco0560/codira/commit/d6698538c7bd6e1bae4e5236d83d863b5ccebdc6)), closes [#57](https://github.com/marco0560/codira/issues/57)


### Performance Improvements

* **embeddings:** cache vectors by content hash ([8be0c79](https://github.com/marco0560/codira/commit/8be0c79c7b297483c52a6c9ab0f5b9e0d9dc1566))

## [1.43.2](https://github.com/marco0560/codira/compare/v1.43.1...v1.43.2) (2026-06-06)


### Bug Fixes

* **backend:** make embedding writes idempotent ([7077a95](https://github.com/marco0560/codira/commit/7077a95a132bda579aa2b81ef2399e236996c0d0))

## [1.43.1](https://github.com/marco0560/codira/compare/v1.43.0...v1.43.1) (2026-06-06)


### Bug Fixes

* **analyzer:** preserve unicode markdown stable IDs ([c7b10de](https://github.com/marco0560/codira/commit/c7b10de47961018f1ef39b7173ca42a78f0529b8))

# [1.43.0](https://github.com/marco0560/codira/compare/v1.42.3...v1.43.0) (2026-06-04)


### Bug Fixes

* **indexer:** persist analyzer config fingerprints ([539fcf0](https://github.com/marco0560/codira/commit/539fcf012d285ba5639f9adf1999e297c8505a68))


### Features

* **config:** add embedding calibration command ([84aab99](https://github.com/marco0560/codira/commit/84aab99e178afa57de20dc00300d87fe5e8ba76c))
* **config:** add persistent runtime configuration ([0b1f573](https://github.com/marco0560/codira/commit/0b1f573aee220fec4bf7cd1095ace4a0e56da619))
* **config:** expose calibrated embeddings make target ([6c04a5e](https://github.com/marco0560/codira/commit/6c04a5e038f9c68f08bed3c818d0b0ac11e657fb)), closes [#28](https://github.com/marco0560/codira/issues/28)
* **config:** generate full default config ([f3dc0d1](https://github.com/marco0560/codira/commit/f3dc0d16910e8adcddd89c0635f604f5c6ac95d2))
* **config:** inject plugin configuration ([6152a23](https://github.com/marco0560/codira/commit/6152a23f2fed0702fcd0cc3fdf3a4b215261fd87))
* **config:** merge configuration runtime system ([95cba8e](https://github.com/marco0560/codira/commit/95cba8ee9109fc9149b3c9e6bcc2e344c03f4092)), closes [#17](https://github.com/marco0560/codira/issues/17) [#27](https://github.com/marco0560/codira/issues/27) [#28](https://github.com/marco0560/codira/issues/28)
* **config:** support embedding gpu calibration metadata ([442ed21](https://github.com/marco0560/codira/commit/442ed2174ca37004c7d4340538b0401e7be9a5ba)), closes [#28](https://github.com/marco0560/codira/issues/28)
* **plugins:** configure first-party plugins ([282eb42](https://github.com/marco0560/codira/commit/282eb42512ffb54e28f484790cb3b584ab7701cf))

## [1.42.3](https://github.com/marco0560/codira/compare/v1.42.2...v1.42.3) (2026-06-03)


### Bug Fixes

* **dev:** corrected use of /tmp/uv-cache  in makefile ([68a4379](https://github.com/marco0560/codira/commit/68a437907a9e0a36a571fcdd976e8866c8098b88))

## [1.42.2](https://github.com/marco0560/codira/compare/v1.42.1...v1.42.2) (2026-06-03)


### Bug Fixes

* **cli:** help was absent in capability contracts ([68c0125](https://github.com/marco0560/codira/commit/68c0125663eeb55fa835baa160472b1f1e823686))

## [1.42.1](https://github.com/marco0560/codira/compare/v1.42.0...v1.42.1) (2026-06-03)


### Bug Fixes

* **bootstrap:** update uv uninstall command ([8210b90](https://github.com/marco0560/codira/commit/8210b90b96488a29573dcaad3cd6b61df9764a90))

# [1.42.0](https://github.com/marco0560/codira/compare/v1.41.0...v1.42.0) (2026-06-03)


### Bug Fixes

* **schema:** declare docs capability channel ([affa206](https://github.com/marco0560/codira/commit/affa2068940bb64bc9d50c367e9aac60be600f3a))


### Features

* **analyzer:** add documentation source extraction ([85bb995](https://github.com/marco0560/codira/commit/85bb995d37c165468adf09d554b75ced2f18714f))
* **analyzer:** add text documentation analyzer ([e71623b](https://github.com/marco0560/codira/commit/e71623bbfc796adf878beac71c571c80676b1e9f))
* **analyzer:** index doxygen documentation artifacts ([3b93c02](https://github.com/marco0560/codira/commit/3b93c02bf09bce1e933dc8be2b970cd3eab67bc4))
* **backend:** persist documentation embeddings ([b10cce9](https://github.com/marco0560/codira/commit/b10cce923522edc8897c486ae7c8d36195444ca8))
* **cli:** add docs retrieval command ([4bc6a17](https://github.com/marco0560/codira/commit/4bc6a17f342a2c6876087ee5a2e10b1cb5fd53d8))
* **context:** add docs retrieval channel ([426b22a](https://github.com/marco0560/codira/commit/426b22a36f8accaeee5c404ce919107b1ae2b53b))
* **context:** add docs v2 ranking safeguards ([7fe1858](https://github.com/marco0560/codira/commit/7fe18583773ba6a3f9efddc7248eeda26ee446a9))
* **context:** add documentation retrieval channel ([f9cff90](https://github.com/marco0560/codira/commit/f9cff90a13bf8629e64d2b9b652b9dc1023353fb)), closes [#3](https://github.com/marco0560/codira/issues/3) [#3](https://github.com/marco0560/codira/issues/3)
* **context:** boost docs path documentation ([cb23611](https://github.com/marco0560/codira/commit/cb236117e85a43f650a6a76e7ebb88ba1101b0d9)), closes [#3](https://github.com/marco0560/codira/issues/3)
* **contracts:** add documentation artifact model ([8951bda](https://github.com/marco0560/codira/commit/8951bdaba6a7654b46fe2641914451108b87d5ad)), closes [#3](https://github.com/marco0560/codira/issues/3)

# [1.41.0](https://github.com/marco0560/codira/compare/v1.40.1...v1.41.0) (2026-06-02)


### Features

* **query:** complete signal aggregation migration ([82a9e8d](https://github.com/marco0560/codira/commit/82a9e8d19c909da120ece8ce5614dd34ce7bb6e0)), closes [#32](https://github.com/marco0560/codira/issues/32)
* **query:** merge signal aggregation migration ([247ec7c](https://github.com/marco0560/codira/commit/247ec7ccde0a3efbb54cb8c57de890d83717b5fe)), closes [#32](https://github.com/marco0560/codira/issues/32)

## [1.40.1](https://github.com/marco0560/codira/compare/v1.40.0...v1.40.1) (2026-06-01)


### Bug Fixes

* **dev:** paginate GitHub snapshot aliases ([9b8f043](https://github.com/marco0560/codira/commit/9b8f043dad206885201893d026f79beed5bd823a)), closes [#29](https://github.com/marco0560/codira/issues/29)

# [1.40.0](https://github.com/marco0560/codira/compare/v1.28.0...v1.40.0) (2026-05-31)


### Release

* **package:** align core, plugin, backend, and bundle release metadata at 1.40.0

# [1.28.0](https://github.com/marco0560/codira/compare/v1.27.0...v1.28.0) (2026-05-31)


### Bug Fixes

* **storage:** rebuild stale schema indexes ([0d916b7](https://github.com/marco0560/codira/commit/0d916b710a626f6c7aa6b622f8aca1d48ab5d0bc))


### Features

* **analyzer:** label unresolved relation targets ([98ee863](https://github.com/marco0560/codira/commit/98ee863d1f96fd8f2e83de4965a3cc4f34e5a852))
* **analyzer:** merge unresolved target labels ([0dde33e](https://github.com/marco0560/codira/commit/0dde33e3a7a67dce874d6bf21da8a7e5367cb8fd)), closes [#31](https://github.com/marco0560/codira/issues/31)

# [1.27.0](https://github.com/marco0560/codira/compare/v1.26.1...v1.27.0) (2026-05-31)


### Features

* **dev:** rename baseline script and add manifest argument ([5ef6c5d](https://github.com/marco0560/codira/commit/5ef6c5d347b31c602b1b305de9f0c3ae18e0f4f5))

## [1.26.1](https://github.com/marco0560/codira/compare/v1.26.0...v1.26.1) (2026-05-31)


### Bug Fixes

* **package:** handle benchmark indexing edge cases ([0c83ccc](https://github.com/marco0560/codira/commit/0c83ccce993cb05e4fd51ece85e748e01fb997ac))

# [1.26.0](https://github.com/marco0560/codira/compare/v1.25.0...v1.26.0) (2026-05-28)


### Bug Fixes

* **backend:** DuckDB now rebuilds derived graph tables ([3606042](https://github.com/marco0560/codira/commit/36060425a906fa154779bdd22cc7447823de1fe8))
* **cli:** Invalid --path values now fail with a message ([b62d4aa](https://github.com/marco0560/codira/commit/b62d4aaf3280eb818f374767bcf718ef045065d4))
* **indexer:** reuse backend warm-planning connection ([45cfc60](https://github.com/marco0560/codira/commit/45cfc6098a30c34cf9de3268f61e4551584f361b))


### Features

* **backend:** harden backend storage boundaries ([062f080](https://github.com/marco0560/codira/commit/062f080b525b6df7f76a1426cb22e55ad9d4fa82))
* **backend:** refactor index sessions and validation tooling ([c7c3ff1](https://github.com/marco0560/codira/commit/c7c3ff166ed8355a01540c97dd28a6d30a28072f))


### Performance Improvements

* **backend:** batch DuckDB relationship writes ([f393e57](https://github.com/marco0560/codira/commit/f393e5798a475c06bdc10a15a718a313dc3a1b97))
* **backend:** batch DuckDB structural writes ([0bc74a7](https://github.com/marco0560/codira/commit/0bc74a7dab11aa00184dbea43e68246a5c72981d)), closes [#30](https://github.com/marco0560/codira/issues/30)
* **backend:** complete DuckDB backend performance work ([e72e57d](https://github.com/marco0560/codira/commit/e72e57d2f78b7eeac4329a7d85c46bb86024e751)), closes [#30](https://github.com/marco0560/codira/issues/30) [#30](https://github.com/marco0560/codira/issues/30)
* **backend:** index DuckDB symbol detail lookups ([7e0a257](https://github.com/marco0560/codira/commit/7e0a257bb8ed43bdf0cfb1a889930a1516988602))
* **backend:** score DuckDB embeddings in SQL ([9172664](https://github.com/marco0560/codira/commit/9172664fdc0b5185608a29a8bf356e8713b9b58a))
* **backend:** stabilize benchmark runtime measurements ([46d9fa4](https://github.com/marco0560/codira/commit/46d9fa49bf408dd760d23ac3dabe3a4632498856))
* **backend:** stabilize DuckDB reused embedding counts ([12c118d](https://github.com/marco0560/codira/commit/12c118de23fbe02bd1956d964ab01080f8df7013)), closes [#30](https://github.com/marco0560/codira/issues/30)
* **backend:** tune DuckDB warm and graph lookups ([4c5ed48](https://github.com/marco0560/codira/commit/4c5ed48cbca110c490857a6efdf7d43ef67a4a81))
* **cli:** skip backend freshness reads for queries ([ce9d784](https://github.com/marco0560/codira/commit/ce9d7847cc62dbacd97719d4cddb3c1a53476b68)), closes [#30](https://github.com/marco0560/codira/issues/30)
* **context:** narrow docstring issue lookups ([b17cfde](https://github.com/marco0560/codira/commit/b17cfde5d473adbfcec663acd37194e7ea47767f)), closes [#30](https://github.com/marco0560/codira/issues/30)
* **embeddings:** batch session embedding writes ([879689e](https://github.com/marco0560/codira/commit/879689e25a7e3c5077c6d66bfe1a9dbd309f7095))
* **indexer:** skip rebuild after failure-only runs ([8b4aaec](https://github.com/marco0560/codira/commit/8b4aaecb87e51abe44da11c33c99f97507dfa266))
* **semantic:** raise default embedding batch size ([9182584](https://github.com/marco0560/codira/commit/91825847d419f7bfb667a160ea527133f8a6d94a)), closes [#30](https://github.com/marco0560/codira/issues/30)

# [1.25.0](https://github.com/marco0560/codira/compare/v1.24.2...v1.25.0) (2026-05-20)


### Features

* **analyzer:** add first-party c++ analyzer ([195b8ee](https://github.com/marco0560/codira/commit/195b8eeca19fd1962f356657173807ab29aba737))
* **analyzer:** merge c++ analyzer branch ([adc67a7](https://github.com/marco0560/codira/commit/adc67a7261dab050d45cca296be1ee0659588337))

## [1.24.2](https://github.com/marco0560/codira/compare/v1.24.1...v1.24.2) (2026-05-18)


### Bug Fixes

* **dev:** eliminated null-byte artifact that failed github action ([2ce1c7f](https://github.com/marco0560/codira/commit/2ce1c7f5ec976c971265fb763c1c525194c11b92))

## [1.24.1](https://github.com/marco0560/codira/compare/v1.24.0...v1.24.1) (2026-05-17)


### Bug Fixes

* **cli:** mark the active backend in plugin reports ([9e52022](https://github.com/marco0560/codira/commit/9e52022994ec557d8418b35d55bea2126d5cf33a))

# [1.24.0](https://github.com/marco0560/codira/compare/v1.23.7...v1.24.0) (2026-05-17)


### Bug Fixes

* **dev:** resolve semgrep from repo interpreter env ([0a0118f](https://github.com/marco0560/codira/commit/0a0118fa2945d9034b6ccb95ed198adbc5094cc2))
* **tests:** keep wheel discovery build offline-safe ([24a684b](https://github.com/marco0560/codira/commit/24a684bf58198a0c039a66136f54b48ba95c6a02))


### Features

* **config:** add allowlisted semgrep architecture guardrails ([f3ff8cd](https://github.com/marco0560/codira/commit/f3ff8cd01746382e1565de514da9862166f433ae))
* **config:** complete phase 3 semgrep policy integration ([91b0c3c](https://github.com/marco0560/codira/commit/91b0c3c9aae61c8373dcbdc761f90880fc3ad03f))
* **config:** integrate semgrep into repository validation ([c162061](https://github.com/marco0560/codira/commit/c162061b3beaa3b951bb9b269260a2a13a32a2fe)), closes [#13](https://github.com/marco0560/codira/issues/13)
* **config:** introduce initial semgrep architecture rules ([40c332a](https://github.com/marco0560/codira/commit/40c332ad228f6881e38c76869ea7a8c5aaff0ad4)), closes [#13](https://github.com/marco0560/codira/issues/13)
* **config:** route semgrep state through repo tool runner ([877748d](https://github.com/marco0560/codira/commit/877748da9334d40d561ef3a9e80750369de471e8))
* **config:** simplify repo tool runner and coverage reporting ([54b98c5](https://github.com/marco0560/codira/commit/54b98c51989c1fb24317e68be6e11194f9d36b79)), closes [#13](https://github.com/marco0560/codira/issues/13)
* **dev:** integrate semgrep guardrails ([bc71818](https://github.com/marco0560/codira/commit/bc71818f317106a65dc06d4b56c8df25fba4343e)), closes [#13](https://github.com/marco0560/codira/issues/13)

## [1.23.7](https://github.com/marco0560/codira/compare/v1.23.6...v1.23.7) (2026-05-16)


### Bug Fixes

* **contracts:** harden analyzer and backend typing invariants ([331f352](https://github.com/marco0560/codira/commit/331f3524d233549aa70bf0a189cd1ce3948d2c73))

## [1.23.6](https://github.com/marco0560/codira/compare/v1.23.5...v1.23.6) (2026-05-09)


### Bug Fixes

* **tests:** fixed test for ci environment not providing pip ([90e4428](https://github.com/marco0560/codira/commit/90e4428fa754543361bb1bf47739d84c05bc22e2))

## [1.23.5](https://github.com/marco0560/codira/compare/v1.23.4...v1.23.5) (2026-05-09)


### Bug Fixes

* **backend:** restore DuckDB parity with SQLite index behavior ([a46a9db](https://github.com/marco0560/codira/commit/a46a9db9a428c39fe9f01db67618375c592d07a9)), closes [#10](https://github.com/marco0560/codira/issues/10)

## [1.23.4](https://github.com/marco0560/codira/compare/v1.23.3...v1.23.4) (2026-05-09)


### Bug Fixes

* **backend:** replace DuckDB savepoints with shared transactions ([2193b60](https://github.com/marco0560/codira/commit/2193b60b3db2e9213c1dfd7886b8176ea07ae7e7)), closes [#10](https://github.com/marco0560/codira/issues/10)

## [1.23.3](https://github.com/marco0560/codira/compare/v1.23.2...v1.23.3) (2026-05-09)


### Bug Fixes

* **dev:** make repo tooling backend-aware and uv-native ([0c3090a](https://github.com/marco0560/codira/commit/0c3090ac6601348c36d24642f55ee3faf46d8a93))

## [1.23.2](https://github.com/marco0560/codira/compare/v1.23.1...v1.23.2) (2026-05-09)


### Bug Fixes

* **ci:** make repo validation uv-native ([306849e](https://github.com/marco0560/codira/commit/306849e7bce83f4ed614b07dd51772487a9cd540))

## [1.23.1](https://github.com/marco0560/codira/compare/v1.23.0...v1.23.1) (2026-05-09)


### Bug Fixes

* **dev:** protected from clean-repo deletion the benchmarks directory ([911ccf5](https://github.com/marco0560/codira/commit/911ccf560f14038e5ab3df03c367cb1761d7237d))

# [1.23.0](https://github.com/marco0560/codira/compare/v1.22.1...v1.23.0) (2026-05-09)


### Features

* **backend:** implement duckdb backend lifecycle ([835d2d6](https://github.com/marco0560/codira/commit/835d2d6f4065a059bed1b7b7e6cbf9d1eb4724de))
* **backend:** integrate duckdb activation path ([0efb1f8](https://github.com/marco0560/codira/commit/0efb1f8638bf9bbb5eecf45abbf2847f3f2066f0))
* **backend:** scaffold duckdb backend package ([d18b0bc](https://github.com/marco0560/codira/commit/d18b0bcee62f1bfc01d43dccecb7a6d7b91e0c0a))

## [1.22.1](https://github.com/marco0560/codira/compare/v1.22.0...v1.22.1) (2026-05-03)


### Bug Fixes

* **dev:** aligned git alias generation and test to current repo config ([2c3ee94](https://github.com/marco0560/codira/commit/2c3ee9431fccd3c66de10629a317d0402aac51a1))

# [1.22.0](https://github.com/marco0560/codira/compare/v1.21.8...v1.22.0) (2026-05-03)


### Features

* **query:** persist ctx reference scan rows ([325491f](https://github.com/marco0560/codira/commit/325491f28764588fa3886fbada641df80f55fe90))

## [1.21.8](https://github.com/marco0560/codira/compare/v1.21.7...v1.21.8) (2026-05-03)


### Bug Fixes

* **dev:** aligned AGENTS file to repo structure ([b32cb32](https://github.com/marco0560/codira/commit/b32cb3220df6aa6ea0c0238861041e5fe823f396))

## [1.21.7](https://github.com/marco0560/codira/compare/v1.21.6...v1.21.7) (2026-05-02)


### Bug Fixes

* **indexer:** clarify uncovered analyzer coverage message ([b8c01d2](https://github.com/marco0560/codira/commit/b8c01d22f90a225118cbe816582ed6715772f378))

## [1.21.6](https://github.com/marco0560/codira/compare/v1.21.5...v1.21.6) (2026-05-02)


### Performance Improvements

* **embeddings:** dedupe repeated embedding payloads ([e90c441](https://github.com/marco0560/codira/commit/e90c441658849e7fe6f1be88614e07bdf913dca0))

## [1.21.5](https://github.com/marco0560/codira/compare/v1.21.4...v1.21.5) (2026-05-02)


### Performance Improvements

* **analyzer:** short-circuit JSON analyzer admission ([6039f22](https://github.com/marco0560/codira/commit/6039f22d4f3e835b4d28e6c121696fab6241ff65))

## [1.21.4](https://github.com/marco0560/codira/compare/v1.21.3...v1.21.4) (2026-05-02)


### Performance Improvements

* **query:** bound graph expansion seed fanout ([17bc237](https://github.com/marco0560/codira/commit/17bc237106e7babd10461e817d5bb7319a81fa77))

## [1.21.3](https://github.com/marco0560/codira/compare/v1.21.2...v1.21.3) (2026-05-02)


### Performance Improvements

* **context:** cache reference scan file views ([d5d2a59](https://github.com/marco0560/codira/commit/d5d2a592381e4036dda230ffb62bf07c38191661))

## [1.21.2](https://github.com/marco0560/codira/compare/v1.21.1...v1.21.2) (2026-05-02)


### Performance Improvements

* **semantic:** cache embedding startup helpers ([8998959](https://github.com/marco0560/codira/commit/89989599edec00d49484cb1d06afca570c448ced))

## [1.21.1](https://github.com/marco0560/codira/compare/v1.21.0...v1.21.1) (2026-05-02)


### Performance Improvements

* **registry:** cache plugin discovery snapshots ([8556093](https://github.com/marco0560/codira/commit/85560939f68ed0f138209065c6d44233a469c420))

# [1.21.0](https://github.com/marco0560/codira/compare/v1.20.0...v1.21.0) (2026-05-01)


### Features

* **dev:** adapt benchmark campaign commands per repo ([53fa36f](https://github.com/marco0560/codira/commit/53fa36fd1ab62b2deb566789dd9b7bb0cd69036b))

# [1.20.0](https://github.com/marco0560/codira/compare/v1.19.4...v1.20.0) (2026-05-01)


### Features

* **dev:** extend benchmark campaign command matrix ([a8bcab4](https://github.com/marco0560/codira/commit/a8bcab42193046652ec7ad61ae98334042ecbf77))

## [1.19.4](https://github.com/marco0560/codira/compare/v1.19.3...v1.19.4) (2026-05-01)


### Bug Fixes

* **dev:** harden benchmark campaign startup checks ([7b61f70](https://github.com/marco0560/codira/commit/7b61f70d9b22cdf67f2f3e37ae38f5131bf34182))

## [1.19.3](https://github.com/marco0560/codira/compare/v1.19.2...v1.19.3) (2026-04-30)


### Bug Fixes

* **dev:** capture black wrapper output ([e1a8c4e](https://github.com/marco0560/codira/commit/e1a8c4ede6c30bcc0275280e2e8729f7966ca3f7))

## [1.19.2](https://github.com/marco0560/codira/compare/v1.19.1...v1.19.2) (2026-04-30)


### Bug Fixes

* **dev:** route phase benchmarks through output dir ([004fc51](https://github.com/marco0560/codira/commit/004fc51d7c19c15c94ce93dbd25730b0ac2b081e))

## [1.19.1](https://github.com/marco0560/codira/compare/v1.19.0...v1.19.1) (2026-04-30)


### Bug Fixes

* **dev:** isolate benchmark campaign indexes ([09c5c8c](https://github.com/marco0560/codira/commit/09c5c8cffdf54f6b8b025d3c7ffe8b1a869afebd))

# [1.19.0](https://github.com/marco0560/codira/compare/v1.18.3...v1.19.0) (2026-04-30)


### Features

* **dev:** add benchmark campaign tooling ([a71b6f7](https://github.com/marco0560/codira/commit/a71b6f79ef6b5dc5e3ee73b49162b7fc97ab2753)), closes [#23](https://github.com/marco0560/codira/issues/23)

## [1.18.3](https://github.com/marco0560/codira/compare/v1.18.2...v1.18.3) (2026-04-26)


### Bug Fixes

* **git:** make aliases portable ([4af0eae](https://github.com/marco0560/codira/commit/4af0eaebe8a71761637582d3e304a03664a8dfa5))

## [1.18.2](https://github.com/marco0560/codira/compare/v1.18.1...v1.18.2) (2026-04-26)


### Bug Fixes

* **bootstrap:** align validation wrapper ([2b5f914](https://github.com/marco0560/codira/commit/2b5f91436d3dc02aa294aa7a82a673a44772b9f5))

## [1.18.1](https://github.com/marco0560/codira/compare/v1.18.0...v1.18.1) (2026-04-26)


### Bug Fixes

* **dev:** route validation temp state safely ([15a6740](https://github.com/marco0560/codira/commit/15a674003648c60e27e9515316b76c388c3896e9))

# [1.18.0](https://github.com/marco0560/codira/compare/v1.17.1...v1.18.0) (2026-04-25)


### Features

* **dev:** use symlist in demo workflow ([424e526](https://github.com/marco0560/codira/commit/424e526f800768a1efafe934979c25bb2e90b4cc))

## [1.17.1](https://github.com/marco0560/codira/compare/v1.17.0...v1.17.1) (2026-04-25)


### Bug Fixes

* **cli:** fixed symbol inventory output formatting ([be922cc](https://github.com/marco0560/codira/commit/be922ccae580bb4cede1bc2b29ce57bbb6e38252))

# [1.17.0](https://github.com/marco0560/codira/compare/v1.16.1...v1.17.0) (2026-04-25)


### Bug Fixes

* **config:** exclude node_modules from pytest ([5e6c673](https://github.com/marco0560/codira/commit/5e6c673561602dd8858e8ffa88add4565dbc4abc))


### Features

* **ci:** centralize dev tooling via run_repo_tool and isolate tool state ([68efe8f](https://github.com/marco0560/codira/commit/68efe8fe3cb25bc0637648b43d366518d26950f3)), closes [#19](https://github.com/marco0560/codira/issues/19)
* **cli:** add symlist symbol inventory ([d1a0794](https://github.com/marco0560/codira/commit/d1a07940bf4c9081d1e16ad1ec5456f49b9c2ad2)), closes [#26](https://github.com/marco0560/codira/issues/26)

## [1.16.1](https://github.com/marco0560/codira/compare/v1.16.0...v1.16.1) (2026-04-23)


### Bug Fixes

* **dev:** normalize path handling for local tooling and queries ([3106495](https://github.com/marco0560/codira/commit/3106495599a3c9d1ece41f7d9f03da23b9ba3fa2))

# [1.16.0](https://github.com/marco0560/codira/compare/v1.15.0...v1.16.0) (2026-04-22)


### Features

* **cli:** decouple target and output directories ([8c0ee11](https://github.com/marco0560/codira/commit/8c0ee1117a9a6c1c44a2de430d49450a51643f33)), closes [#19](https://github.com/marco0560/codira/issues/19) [#19](https://github.com/marco0560/codira/issues/19)

# [1.15.0](https://github.com/marco0560/codira/compare/v1.14.0...v1.15.0) (2026-04-22)


### Features

* **analyzer:** broaden C constant symbols ([53f0e51](https://github.com/marco0560/codira/commit/53f0e511c61287790fa9cfc5a03ae148d59b66f6)), closes [#25](https://github.com/marco0560/codira/issues/25)

# [1.14.0](https://github.com/marco0560/codira/compare/v1.13.0...v1.14.0) (2026-04-22)


### Features

* **analyzer:** add bounded C static const declarations ([3450897](https://github.com/marco0560/codira/commit/3450897018d6ce2a24b25a75bddb0f4b925db70e)), closes [#25](https://github.com/marco0560/codira/issues/25)

# [1.13.0](https://github.com/marco0560/codira/compare/v1.12.0...v1.13.0) (2026-04-22)


### Features

* **analyzer:** add C macro declarations ([71e133a](https://github.com/marco0560/codira/commit/71e133afaeaae7f1ae03565118e5f9682e34229b)), closes [#21](https://github.com/marco0560/codira/issues/21)

# [1.12.0](https://github.com/marco0560/codira/compare/v1.11.0...v1.12.0) (2026-04-22)


### Features

* **cli:** add Python constant JSON detail ([d9eda30](https://github.com/marco0560/codira/commit/d9eda30da9c7b81e76ea7f2b8d2744c5f1aa0db2))

# [1.11.0](https://github.com/marco0560/codira/compare/v1.10.0...v1.11.0) (2026-04-22)


### Features

* **analyzer:** add Python named constants ([b4442bc](https://github.com/marco0560/codira/commit/b4442bc3968cbc260434e32a4d4b3e3364974bb5))

# [1.10.0](https://github.com/marco0560/codira/compare/v1.9.0...v1.10.0) (2026-04-22)


### Features

* **analyzer:** add C union declarations ([bc93022](https://github.com/marco0560/codira/commit/bc93022313363282805c9820dab43d20bbc526a2))

# [1.9.0](https://github.com/marco0560/codira/compare/v1.8.0...v1.9.0) (2026-04-22)


### Features

* **analyzer:** add C enum member metadata ([0cfca75](https://github.com/marco0560/codira/commit/0cfca75b0a1049843e8594177e319273d03fac3c))

# [1.8.0](https://github.com/marco0560/codira/compare/v1.7.0...v1.8.0) (2026-04-22)


### Features

* **analyzer:** add python type alias declarations ([45931ec](https://github.com/marco0560/codira/commit/45931ec33135275cf6c3ebc1e12915cf88865567)), closes [#21](https://github.com/marco0560/codira/issues/21) [#21](https://github.com/marco0560/codira/issues/21)

# [1.7.0](https://github.com/marco0560/codira/compare/v1.6.0...v1.7.0) (2026-04-21)


### Features

* **contracts:** attach overload metadata to callables ([d2bce4e](https://github.com/marco0560/codira/commit/d2bce4e5c53798084d42043d3dc07ff624359222)), closes [#21](https://github.com/marco0560/codira/issues/21) [#21](https://github.com/marco0560/codira/issues/21)
* **query:** add overload evidence to ctx ranking ([a5c733d](https://github.com/marco0560/codira/commit/a5c733d78c3c57e65628f9bf1b6f4855c90a5bca)), closes [#21](https://github.com/marco0560/codira/issues/21)

# [1.6.0](https://github.com/marco0560/codira/compare/v1.5.2...v1.6.0) (2026-04-20)


### Bug Fixes

* **scanner:** ignore typing overload stubs ([0146173](https://github.com/marco0560/codira/commit/0146173c494356e012da737c7911b99967c98295))


### Features

* **release:** add hyperfine benchmark plan ([c1ddb36](https://github.com/marco0560/codira/commit/c1ddb3652c8494f076090773729856f00714607b)), closes [#16](https://github.com/marco0560/codira/issues/16)

## [1.5.2](https://github.com/marco0560/codira/compare/v1.5.1...v1.5.2) (2026-04-19)


### Bug Fixes

* **ci:** added retry to dependancy installation in CI workflow ([533d692](https://github.com/marco0560/codira/commit/533d6924452ac815346e6725cece541f46d5be37))

## [1.5.1](https://github.com/marco0560/codira/compare/v1.5.0...v1.5.1) (2026-04-18)


### Bug Fixes

* **package:** align monorepo plugin metadata ([7317657](https://github.com/marco0560/codira/commit/7317657baee562bcf8cbf8aedcf6eb1b12b462f5))

# [1.5.0](https://github.com/marco0560/codira/compare/v1.4.0...v1.5.0) (2026-04-18)


### Features

* **contracts:** add capability contract export ([b34abdf](https://github.com/marco0560/codira/commit/b34abdf7dc9577018584ace649c1276a42428248)), closes [#7](https://github.com/marco0560/codira/issues/7)
* **contracts:** add capability contract export ([3322ad6](https://github.com/marco0560/codira/commit/3322ad6f2f743395470b737197381b9d02c934fc)), closes [#7](https://github.com/marco0560/codira/issues/7)
* **contracts:** degrade missing capability declarations ([f214fa0](https://github.com/marco0560/codira/commit/f214fa00366a5e768059aa59568d5ec2af660e69))

# [1.4.0](https://github.com/marco0560/codira/compare/v1.3.2...v1.4.0) (2026-04-18)


### Features

* **tests:** introduce memory backend for testing ([30e2142](https://github.com/marco0560/codira/commit/30e2142c47a363abe6d31e0407f428278daafbb5)), closes [#9](https://github.com/marco0560/codira/issues/9)

## [1.3.2](https://github.com/marco0560/codira/compare/v1.3.1...v1.3.2) (2026-04-17)


### Bug Fixes

* **package:** align sqlite backend package release ([231e23e](https://github.com/marco0560/codira/commit/231e23e9ae806c99b0c4a13a02412972d54458c4))

## [1.3.1](https://github.com/marco0560/codira/compare/v1.3.0...v1.3.1) (2026-04-16)


### Bug Fixes

* **dev:** limit log alias to 50 commits to avoid noise ([55ed049](https://github.com/marco0560/codira/commit/55ed049c6a423c71a1a6ab72e75b86f81c73bd7c))

# [1.3.0](https://github.com/marco0560/codira/compare/v1.2.0...v1.3.0) (2026-04-16)


### Features

* **backend:** decouple backend from sqlite ([743fd1d](https://github.com/marco0560/codira/commit/743fd1d1b20fdb12eb68245ae69c240d0286f633)), closes [#8](https://github.com/marco0560/codira/issues/8)

# [1.2.0](https://github.com/marco0560/codira/compare/v1.1.7...v1.2.0) (2026-04-14)


### Features

* **cli:** add audit aggregation functionality only in non-JSON mode ([0028d67](https://github.com/marco0560/codira/commit/0028d6718f5d3d78955c084c9043833bf04a24c3))

## [1.1.7](https://github.com/marco0560/codira/compare/v1.1.6...v1.1.7) (2026-04-13)


### Bug Fixes

* **docs:** restore generated site navigation ([aab26df](https://github.com/marco0560/codira/commit/aab26df349c43ee433fa5a6bf213b77e5122ec74))

## [1.1.6](https://github.com/marco0560/codira/compare/v1.1.5...v1.1.6) (2026-04-13)


### Bug Fixes

* **ci:** made poetry play nice with scm-tools ([ba22c8f](https://github.com/marco0560/codira/commit/ba22c8fae2d4f89eeeab1380f3646cb8418305b9))
* **tests:** update dependency versions in test ([8e6d29e](https://github.com/marco0560/codira/commit/8e6d29e41e7f85ce0063b5cef28133700ffe52d3))

## [1.1.5](https://github.com/marco0560/codira/compare/v1.1.4...v1.1.5) (2026-04-13)


### Bug Fixes

* **ci:** fetch tags for editable package versions ([1664f42](https://github.com/marco0560/codira/commit/1664f4276b7a484d05be06bb1edb1dc029a020e4))

## [1.1.4](https://github.com/marco0560/codira/compare/v1.1.3...v1.1.4) (2026-04-13)


### Bug Fixes

* **ci:** keep core checkout installed during package setup ([5b6281f](https://github.com/marco0560/codira/commit/5b6281f2d147ae51c951eee40fdaf5745472ed99))

## [1.1.3](https://github.com/marco0560/codira/compare/v1.1.2...v1.1.3) (2026-04-12)


### Bug Fixes

* **ci:** tighten versioning configuration ([c38c777](https://github.com/marco0560/codira/commit/c38c777a23fa5524ed7b3b7341225d13f2194b13))
* **dev:** typo in script ([9dc1990](https://github.com/marco0560/codira/commit/9dc19905bc4833f31afba83cd8778c092192ae7f))

## [1.1.2](https://github.com/marco0560/codira/compare/v1.1.1...v1.1.2) (2026-04-12)


### Bug Fixes

* **ci:** update pyproject.toml for versioning and packaging ([d570b87](https://github.com/marco0560/codira/commit/d570b876ccb8ae9bcac6449eeaa0aad65d4fc926))

## [1.1.1](https://github.com/marco0560/codira/compare/v1.1.0...v1.1.1) (2026-04-12)


### Bug Fixes

* **coverage:** ignore py.typed files in coverage audit ([1edba6c](https://github.com/marco0560/codira/commit/1edba6c5a79e96846f74f8f79911c821be970fac))
* **indexer:** ignore .py.typed files in coverage audit ([7128c75](https://github.com/marco0560/codira/commit/7128c75929d9752b6c5df36bb4192dc61e44da24))

# [1.1.0](https://github.com/marco0560/codira/compare/v1.0.2...v1.1.0) (2026-04-12)


### Features

* **ci:** update sentence-transformers dependency to 5.4 ([0999d50](https://github.com/marco0560/codira/commit/0999d50d4e7346492cbeeaf3411380bb63e8cdaa))

## [1.0.2](https://github.com/marco0560/codira/compare/v1.0.1...v1.0.2) (2026-04-12)


### Bug Fixes

* **dev:** moved to poetry, fixed git aliases, added audit script ([4749487](https://github.com/marco0560/codira/commit/4749487d13298e75b882d2a7dd820e468abe25c1))

## [1.0.1](https://github.com/marco0560/codira/compare/v1.0.0...v1.0.1) (2026-04-12)


### Bug Fixes

* **version:** avoid generated module import in source checkouts ([137c239](https://github.com/marco0560/codira/commit/137c23943beca998ad2fcfe8f6365348234be403))

# Changelog

## 1.0.0 - 2026-04-11

### Added

- Publish the first public `codira` package set:
  - `codira`
  - `codira-analyzer-python`
  - `codira-analyzer-json`
  - `codira-analyzer-c`
  - `codira-analyzer-bash`
  - `codira-backend-sqlite`
  - `codira-bundle-official`
- Provide the `codira` CLI with the mnemonic command set:
  `index`, `cov`, `sym`, `emb`, `calls`, `refs`, `audit`, `ctx`, and
  `plugins`.
- Support installed first-party analyzer and backend discovery through
  `codira.analyzers` and `codira.backends` entry points.
- Provide the official bundle install target:
  `pip install codira-bundle-official`.

### Changed

- Rename the project from the historical working name `repoindex` to
  `codira`.
- Rename public Python packages, plugin packages, command names, state
  directory paths, environment variables, and plugin entry-point groups to the
  `codira` identity.
- Start the public `codira` release line at `1.0.0`.

### Notes

- The old `repoindex` repository remains public and archived for historical
  reference.
- The old `repoindex` package line is not a compatibility surface for
  `codira`.
