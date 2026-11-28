import type { CompetitorInput, CompetitorRead } from '../../services/workspace';

export function competitorInput(item: CompetitorRead): CompetitorInput {
  return {
    name: item.name,
    website: item.website,
    description: item.description,
    company: item.company,
    category: item.category,
    country: item.country,
    founded_year: item.founded_year,
    followed: item.followed,
  };
}
