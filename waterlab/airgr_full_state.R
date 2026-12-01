# Native end states from identical warmup and each daily run prefix.
# The first UH cell is the flow released this day (already in Q), not
# remaining storage. Save all 20+40 native UH values for independent audit.
args <- commandArgs(trailingOnly=TRUE)
stopifnot(length(args)==5)
library(airGR)
stopifnot(as.character(packageVersion("airGR"))=="1.7.6")
options(digits=17)
d <- read.csv(args[1], stringsAsFactors=FALSE)
stopifnot(nrow(d)==425)
im <- CreateInputsModel(FUN_MOD=RunModel_GR4J, DatesR=as.POSIXct(d$date,tz="UTC",format="%Y-%m-%d"), Precip=d$rain_mm, PotEvap=d$pet_mm, verbose=FALSE)
param <- c(as.numeric(args[3]),0,as.numeric(args[4]),as.numeric(args[5]))
run <- function(warm, eval) {
  opt <- CreateRunOptions(FUN_MOD=RunModel_GR4J, InputsModel=im, IndPeriod_WarmUp=warm, IndPeriod_Run=eval, Outputs_Sim="all", warnings=FALSE, verbose=FALSE)
  RunModel_GR4J(InputsModel=im, RunOptions=opt, Param=param)
}
row <- function(z, idx) {
  st <- z$StateEnd
  u1 <- st$UH$UH1; u2 <- st$UH$UH2
  stopifnot(length(u1)==20, length(u2)==40)
  stopifnot(all(is.finite(c(u1,u2,st$Store$Prod,st$Store$Rout))))
  stopifnot(abs(u1[1]-tail(z$Q9,1))<1e-9, abs(u2[1]-tail(z$Q1,1))<1e-9)
  vals <- c(prod_mm=st$Store$Prod,rout_mm=st$Store$Rout,
    rain_mm=tail(z$Precip,1),pet_mm=tail(z$PotEvap,1),aet_mm=tail(z$AE,1),
    q_mm=tail(z$Qsim,1),exchange_mm=tail(z$AExch,1),
    setNames(u1,paste0("uh1_",seq_along(u1))),setNames(u2,paste0("uh2_",seq_along(u2))))
  data.frame(date=d$date[idx],as.list(vals),check.names=FALSE)
}
rows <- list(row(run(0L,1:365),365L))
for (i in 366:425) {
  z <- run(1:365,seq.int(366L,i))
  rows[[length(rows)+1L]] <- row(z,i)
}
write.csv(do.call(rbind,rows),args[2],row.names=FALSE)
cat("AIRGR_FULL_NATIVE_STATE_VERSION=1.7.6\n")
