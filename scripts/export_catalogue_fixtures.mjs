import {writeFile} from 'node:fs/promises';
import {genres, key, labels, titles} from '../apps/web/src/lib/catalogue.ts';

const fixture = {
  genres: genres.map(name => ({slug: key(name), name})),
  labels,
  titles,
};
await writeFile(
  new URL('../apps/api/app/db/catalogue_fixtures.json', import.meta.url),
  JSON.stringify(fixture, null, 2) + '\n',
);
