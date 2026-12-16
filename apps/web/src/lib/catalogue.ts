// P1.2 seed export and fixture parity tests only. Runtime discovery uses catalogue-api.ts.
export const genres = ['Action','Adventure','Animation','Comedy','Crime','Documentary','Drama','Family','Fantasy','History','Horror','Mystery','Romance','Science Fiction','Thriller','War','Western','Music','Sport','Biography'];
export const key = (text: string) => text.toLowerCase().replaceAll(' ', '-');

export interface Title {
  id: string; slug: string; title: string; description: string;
  type: 'movie' | 'series' | 'tv';
  industry: string; genres: string[]; language: string; audio: string[];
  subtitles: string[]; country: string; year: number; minutes?: number;
  poster: string; backdrop: string; classification: string;
  rating: number; popularity: number; added: string;
}

type Seed = [string, string, Title['type'], string, string, string[], number];
const seeds: Seed[] = [
 ['The Last Monsoon','A radio archivist follows a signal through a city about to disappear beneath the rain.','movie','bollywood','hindi',['Drama','Mystery'],2026],
 ['Crimson Metro','A courier races the last train to expose a conspiracy running beneath the city.','movie','bollywood','hindi',['Action','Thriller'],2025],
 ['Paper Kingdom','A reluctant heir and a street artist try to save a forgotten theatre.','movie','bollywood','hindi',['Romance','Drama'],2024],
 ['Midnight Raga','A musician chases a missing melody across the festival circuit.','movie','bollywood','hindi',['Music','Mystery'],2025],
 ['Signal Beyond','A lone survey crew intercepts a transmission from its own future.','movie','hollywood','english',['Science Fiction','Mystery'],2025],
 ['Ember Line','Two strangers cross a mountain pass while a winter town goes dark.','movie','hollywood','english',['Thriller','Adventure'],2026],
 ['Glass County','A field reporter pieces together the story of a vanished observatory.','movie','hollywood','english',['Crime','Drama'],2024],
 ['Orbit of Dust','A repair crew takes an unlikely assignment on a drifting station.','movie','hollywood','english',['Action','Science Fiction'],2023],
 ['The Ledger Room','A junior investigator tracks a trail of coded receipts through Mumbai.','series','bollywood','hindi',['Crime','Thriller'],2025],
 ['North of Tomorrow','A team mapping the Arctic finds evidence of a city erased from the record.','series','hollywood','english',['Adventure','Mystery'],2026],
 ['Lantern Coast','Three siblings return to a fishing town to reopen its cinema.','series','tamil-cinema','tamil',['Family','Drama'],2024],
 ['Sunday Table','Neighbours share stories over a weekly dinner that never goes to plan.','tv','bollywood','hindi',['Family','Comedy'],2025],
 ['Field Notes','Scientists document unusual habitats just outside familiar cities.','tv','hollywood','english',['Documentary','Adventure'],2024],
 ['Aurora Market','A night market becomes the backdrop for small stories about second chances.','tv','korean-cinema','korean',['Romance','Drama'],2026],
];
export const titles: Title[] = seeds.map(([title, description, type, industry, language, categories, year], i) => ({
 id: 'fixture-' + (i+1), slug: key(title), title, description, type, industry, language,
 genres: categories.map(key), audio: title === 'Signal Beyond' ? ['english','hindi'] : [language], subtitles: ['english'],
 country: industry === 'hollywood' ? 'us' : industry === 'korean-cinema' ? 'kr' : 'in',
 year, minutes: type === 'movie' ? 98+i : undefined, poster: '/art/'+key(title)+'.jpg',
 backdrop: '/art/'+key(title)+'.jpg', classification: 'Unrated fixture',
 rating: 7+(i%11)/10, popularity: 100-i, added: '2026-01-'+String(15-i).padStart(2,'0'),
}));

export const labels: Record<string,string> = {bollywood:'Bollywood',hollywood:'Hollywood','tamil-cinema':'Tamil cinema','korean-cinema':'Korean cinema',in:'India',us:'United States',kr:'South Korea',movie:'Movie',series:'Web series',tv:'TV show'};
