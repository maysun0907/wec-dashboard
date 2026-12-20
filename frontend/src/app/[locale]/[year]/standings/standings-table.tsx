"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ClassBadge } from "@/components/class-badge";
import { ManufacturerLogo } from "@/components/manufacturer-logo";
import { PublicLink } from "@/components/public-link";
import type { ChampionshipClass } from "@/lib/api";

type Row = {
  key: string;
  position: number;
  name: string;
  href?: string;
  detail?: string;
  logoUrl?: string | null;
  points: number;
};

export function StandingsTable({
  title,
  note,
  columns,
  raceClass,
  rows,
}: {
  title: string;
  note?: string;
  columns: { position: string; name: string; points: string };
  raceClass: ChampionshipClass;
  rows: Row[];
}) {
  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between">
          <CardTitle>{title}</CardTitle>
          <ClassBadge raceClass={raceClass} />
        </div>
        {note && (
          <p className="text-xs text-muted-foreground">{note}</p>
        )}
      </CardHeader>
      <CardContent className="px-0">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-12 pl-4">{columns.position}</TableHead>
              <TableHead>{columns.name}</TableHead>
              <TableHead className="pr-4 text-right">{columns.points}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((r) => (
              <TableRow key={r.key}>
                <TableCell className="pl-4 font-mono tabular-nums">
                  {r.position}
                </TableCell>
                <TableCell>
                  <div className="flex items-center gap-2">
                    {r.logoUrl !== undefined && (
                      <ManufacturerLogo
                        src={r.logoUrl}
                        name={r.name}
                        size="md"
                      />
                    )}
                    <div className="min-w-0">
                      <div className="font-medium">
                        {r.href ? (
                          <PublicLink
                            href={r.href}
                            className="hover:text-[var(--racing-red)]"
                          >
                            {r.name}
                          </PublicLink>
                        ) : (
                          r.name
                        )}
                      </div>
                      {r.detail && (
                        <div className="text-xs text-muted-foreground">
                          {r.detail}
                        </div>
                      )}
                    </div>
                  </div>
                </TableCell>
                <TableCell className="pr-4 text-right font-mono tabular-nums">
                  {r.points}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}
